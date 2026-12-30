from __future__ import annotations

import ipaddress
import json
import logging
import os
import threading
from datetime import UTC, datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import click
from dotenv import load_dotenv
from flask import Flask, g, jsonify, make_response, render_template, request, session
from flask_babel import get_locale as babel_get_locale
from flask_babel import gettext as babel_gettext
from flask_login import LoginManager
from flask_wtf.csrf import generate_csrf
from sqlalchemy.exc import OperationalError, ProgrammingError
from werkzeug.middleware.proxy_fix import ProxyFix

try:
    from backend.extensions import babel, csrf, db, limiter, mail, migrate
except ModuleNotFoundError:
    from .extensions import babel, csrf, db, limiter, mail, migrate

from .security_logging import log_security_event
from .statuses import (
    REQUEST_STATUS_META,
    REQUEST_STATUS_ORDER,
    normalize_request_status,
)

try:
    from backend.models import AdminUser
except ModuleNotFoundError:
    from models import AdminUser

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(BASE_DIR, "..", "..", ".."))
_DOTENV_CANDIDATES = (
    os.path.join(PROJECT_ROOT, ".env"),
    os.path.join(PROJECT_ROOT, "backend", ".env"),
)
PARIS_TZ = ZoneInfo("Europe/Paris")


def _load_runtime_dotenv(*, override: bool = False) -> list[str]:
    loaded_paths: list[str] = []
    for candidate in _DOTENV_CANDIDATES:
        if os.path.exists(candidate):
            load_dotenv(candidate, override=override)
            loaded_paths.append(candidate)
    return loaded_paths


_load_runtime_dotenv()

SUPPORTED_LOCALES = (
    "fr",
    "en",
    "bg",
)
DEFAULT_LOCALE = "fr"

# Guard against duplicate SQLAlchemy event registration under the dev reloader.
_SLOW_SQL_HOOKS_INSTALLED = False
_L10N_MISSING_SEEN: set[str] = set()
_L10N_MISSING_LOCK = threading.Lock()


def _init_sentry_if_configured(app: Flask, env_name: str) -> None:
    """
    Optional Sentry setup. Safe no-op when SENTRY_DSN is absent or SDK is missing.
    """
    dsn = (os.getenv("SENTRY_DSN") or app.config.get("SENTRY_DSN") or "").strip()
    if not dsn:
        app.logger.info("Sentry disabled (SENTRY_DSN not set)")
        return

    try:
        import sentry_sdk
        from sentry_sdk.integrations.flask import FlaskIntegration
    except Exception as exc:
        app.logger.warning("Sentry requested but sentry_sdk is unavailable: %s", exc)
        return

    def _before_send(event, hint):
        # Minimize accidental PII leakage from request payloads.
        request_data = event.get("request")
        if isinstance(request_data, dict):
            request_data.pop("data", None)
            request_data.pop("cookies", None)
            headers = request_data.get("headers")
            if isinstance(headers, dict):
                for key in list(headers.keys()):
                    k = str(key).lower()
                    if k in {"authorization", "cookie", "set-cookie", "x-api-key"}:
                        headers[key] = "[Filtered]"
        return event

    environment = (
        os.getenv("SENTRY_ENVIRONMENT")
        or app.config.get("SENTRY_ENVIRONMENT")
        or env_name
        or "unknown"
    )
    release = (
        os.getenv("SENTRY_RELEASE") or app.config.get("SENTRY_RELEASE") or ""
    ).strip() or None
    try:
        traces_sample_rate = float(
            os.getenv("SENTRY_TRACES_SAMPLE_RATE")
            or app.config.get("SENTRY_TRACES_SAMPLE_RATE")
            or 0.0
        )
    except Exception:
        traces_sample_rate = 0.0

    sentry_sdk.init(
        dsn=dsn,
        integrations=[FlaskIntegration()],
        environment=environment,
        release=release,
        traces_sample_rate=traces_sample_rate,
        send_default_pii=False,
        before_send=_before_send,
    )
    app.logger.info("Sentry enabled (environment=%s)", environment)


def _install_slow_sql_logger(app: Flask) -> None:
    """
    Dev-only: log slow SQL statements to help pinpoint admin disk I/O / N+1 / missing indexes.
    """
    global _SLOW_SQL_HOOKS_INSTALLED
    if _SLOW_SQL_HOOKS_INSTALLED:
        return

    try:
        from time import perf_counter

        from sqlalchemy import event
        from sqlalchemy.engine import Engine
    except Exception:
        return

    # Default lower threshold in dev; override per-run via HC_SLOW_QUERY_MS=10 if needed.
    try:
        SLOW_QUERY_MS = int(os.getenv("HC_SLOW_QUERY_MS", "50"))
    except Exception:
        SLOW_QUERY_MS = 50

    @event.listens_for(Engine, "before_cursor_execute")
    def before_cursor_execute(
        conn, cursor, statement, parameters, context, executemany
    ):
        context._query_start_time = perf_counter()

    @event.listens_for(Engine, "after_cursor_execute")
    def after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        start = getattr(context, "_query_start_time", None)
        if start is None:
            return
        total_ms = (perf_counter() - start) * 1000
        if total_ms >= SLOW_QUERY_MS:
            try:
                app.logger.warning(
                    "SLOW SQL (%.1f ms): %s", total_ms, (statement or "")[:500]
                )
            except Exception:
                pass

    _SLOW_SQL_HOOKS_INSTALLED = True


def _locale_selector():
    """Use the language selected by the visitor."""
    from flask import session

    selected = str(session.get("lang") or "").strip().lower()

    if selected in ("fr", "bg", "en"):
        return selected

    return "fr"


def add_security_headers(app: Flask):
    def _origin_from_url(url: str) -> str:
        try:
            parsed = urlparse(url or "")
            if parsed.scheme and parsed.netloc:
                return f"{parsed.scheme}://{parsed.netloc}"
        except Exception:
            return ""
        return ""

    @app.after_request
    def _set_security_headers(resp):
        # Baseline hardening
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.path == "/admin" or request.path.startswith(
            ("/admin/", "/ops/", "/parents", "/teachers")
        ):
            resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        resp.headers["Permissions-Policy"] = (
            "geolocation=(), microphone=(), camera=(), payment=(), usb=(), fullscreen=(self)"
        )
        resp.headers["X-Frame-Options"] = "DENY"

        content_type = resp.headers.get("Content-Type", "")
        mime = (resp.mimetype or "").lower()
        if (
            mime in {"text/html", "text/plain", "application/json"}
            and "charset=" not in content_type.lower()
        ):
            resp.headers["Content-Type"] = f"{mime}; charset=utf-8"

        plausible_enabled = bool(app.config.get("PLAUSIBLE_ENABLED", False))
        plausible_script_url = (app.config.get("PLAUSIBLE_SCRIPT_URL") or "").strip()
        plausible_api_host = (app.config.get("PLAUSIBLE_API_HOST") or "").strip()

        is_dev_csp = bool(app.debug or app.config.get("DEBUG")) or (
            str(
                app.config.get("ENV")
                or app.config.get("APP_ENV")
                or app.config.get("FLASK_ENV")
                or app.config.get("FLASK_CONFIG")
                or ""
            ).lower()
            in ("dev", "development")
        )

        script_src = ["'self'"]
        style_src = ["'self'", "'unsafe-inline'"]
        font_src = ["'self'"]
        connect_src = ["'self'"]
        img_src = ["'self'", "data:"]
        # Private school gallery previews redirect to the configured storage origin.
        # Limit the exception to gallery pages and one trusted HTTPS origin.
        if request.endpoint in {
            "parent_portal.parent_gallery",
            "school_teacher_portal.teacher_gallery",
            "parent_communications.admin_gallery",
        }:
            from urllib.parse import urlsplit

            try:
                endpoint = urlsplit(
                    os.environ.get("SCHOOL_OBJECT_ENDPOINT", "").strip()
                )
                if (
                    endpoint.scheme == "https"
                    and endpoint.hostname
                    and not endpoint.username
                    and not endpoint.password
                    and endpoint.port in (None, 443)
                    and all(
                        c.isascii() and (c.isalnum() or c in ".-")
                        for c in endpoint.hostname
                    )
                ):
                    img_src.append("https://" + endpoint.hostname)
            except ValueError:
                # Invalid storage configuration must not expand the CSP allowlist.
                pass
        frame_src = ["'self'"]
        # Allow restrained map assets for admin territorial risk map.
        map_tile_origin = "https://*.tile.openstreetmap.org"
        osm_tile_origin = "https://tile.openstreetmap.org"
        carto_tile_origin = "https://*.basemaps.cartocdn.com"
        turnstile_enabled = bool(app.config.get("HC_TURNSTILE_ENABLED", False))
        turnstile_origin = "https://challenges.cloudflare.com"
        if map_tile_origin not in img_src:
            img_src.append(map_tile_origin)
        if osm_tile_origin not in img_src:
            img_src.append(osm_tile_origin)
        if carto_tile_origin not in img_src:
            img_src.append(carto_tile_origin)
        if is_dev_csp:
            for origin in ("https://fonts.googleapis.com",):
                if origin not in style_src:
                    style_src.append(origin)
            if "'unsafe-inline'" not in script_src:
                script_src.append("'unsafe-inline'")
            if "https://fonts.gstatic.com" not in font_src:
                font_src.append("https://fonts.gstatic.com")
            for origin in (
                "http://localhost:*",
                "http://127.0.0.1:*",
                "ws://localhost:*",
                "ws://127.0.0.1:*",
            ):
                if origin not in connect_src:
                    connect_src.append(origin)
        if plausible_enabled:
            script_origin = _origin_from_url(plausible_script_url)
            api_origin = _origin_from_url(plausible_api_host) or script_origin
            if script_origin and script_origin not in script_src:
                script_src.append(script_origin)
            if api_origin and api_origin not in connect_src:
                connect_src.append(api_origin)
        if turnstile_enabled:
            if turnstile_origin not in script_src:
                script_src.append(turnstile_origin)
            if turnstile_origin not in connect_src:
                connect_src.append(turnstile_origin)
            if turnstile_origin not in frame_src:
                frame_src.append(turnstile_origin)

        # CSP enforce policy. Local development is also used from phones over
        # plain HTTP on the LAN; upgrade-insecure-requests would make Safari
        # retry relative CSS/JS/images over HTTPS, where the dev server has no
        # TLS endpoint. Keep the directive for production and HTTPS requests.
        request_host = (request.host or "").split(":", 1)[0].strip("[]").lower()
        try:
            is_private_lan_host = ipaddress.ip_address(request_host).is_private
        except ValueError:
            is_private_lan_host = request_host in {"localhost", "127.0.0.1"}
        is_local_http = not request.is_secure and (is_dev_csp or is_private_lan_host)
        csp_upgrade = "" if is_local_http else "upgrade-insecure-requests"
        csp_enforce = (
            "default-src 'self'; " + f"script-src {' '.join(script_src)}; "
            "script-src-attr 'none'; "
            f"style-src {' '.join(style_src)}; "
            f"img-src {' '.join(img_src)}; "
            + f"font-src {' '.join(font_src)}; "
            + f"connect-src {' '.join(connect_src)}; "
            + f"frame-src {' '.join(frame_src)}; "
            "frame-ancestors 'self'; "
            "form-action 'self'; "
            "base-uri 'self'; "
            "object-src 'none'; " + csp_upgrade
        )
        if request.endpoint in {
            "main.ecole_public_demo",
            "main.ecole_public_demo_asset",
            "admin.admin_ecole_customer_detail",
        } and resp.headers.get("Content-Security-Policy"):
            resp.headers.add("Content-Security-Policy", csp_enforce)
        else:
            resp.headers["Content-Security-Policy"] = csp_enforce

        # Keep Report-Only in parallel for visibility during rollout.
        csp_report_only = f"{csp_enforce.replace('upgrade-insecure-requests', '').rstrip().rstrip(';')}; report-uri /csp-report"
        resp.headers["Content-Security-Policy-Report-Only"] = csp_report_only

        # HSTS only when really on HTTPS and in production-ish env
        if (
            (os.getenv("FLASK_CONFIG") or "").lower() in ("prod", "production")
            or (os.getenv("APP_ENV") or "").lower() == "production"
            or (os.getenv("FLASK_ENV") or "").lower() == "production"
        ):
            if request.is_secure:
                resp.headers["Strict-Transport-Security"] = (
                    "max-age=31536000; includeSubDomains"
                )

        # Strip Server header if present
        resp.headers.pop("Server", None)
        return resp

    return app


def maybe_self_heal_local_sqlite(app, db):
    if __import__("os").getenv("HC_SELFHEAL_RUNNING") == "1":
        app.logger.info("[SELFHEAL] skipped because HC_SELFHEAL_RUNNING=1")
        return

    """
    Local-dev SQLite self-heal only.
    Refuses Postgres/Neon/Render/production.
    Creates backup before deleting any local DB.
    """
    import os
    import shutil
    import subprocess
    import sys
    from datetime import datetime
    from pathlib import Path

    from sqlalchemy import inspect

    skip_selfheal = (
        os.getenv("HC_SKIP_SELFHEAL") == "1" or os.getenv("DISABLE_SELF_HEAL") == "1"
    )
    if skip_selfheal:
        app.logger.info("[SELFHEAL] skipped: self-heal disabled by environment")
        return

    argv = [str(arg).lower() for arg in getattr(sys, "argv", [])]
    if "flask" in " ".join(argv) and "db" in argv:
        app.logger.info("[SELFHEAL] skipped: Flask DB CLI command detected")
        return

    if app.config.get("TESTING") or os.getenv("HELPCHAIN_TESTING") == "1":
        app.logger.info("[SELFHEAL] skipped: testing context")
        return

    uri = str(app.config.get("SQLALCHEMY_DATABASE_URI") or "")

    if not uri.lower().startswith("sqlite:///"):
        return

    if os.getenv("FLASK_ENV") == "production" or os.getenv("RENDER"):
        app.logger.info("[SELFHEAL] skipped: production/cloud env detected")
        return

    database_url = os.getenv("DATABASE_URL", "")
    if database_url.startswith(("postgres://", "postgresql://")):
        app.logger.info("[SELFHEAL] skipped: DATABASE_URL points to Postgres")
        return

    db_path_raw = uri.replace("sqlite:///", "", 1)
    db_path = Path(db_path_raw)

    if not db_path.is_absolute():
        db_path = Path.cwd() / db_path

    try:
        tables = inspect(db.engine).get_table_names()
    except Exception as exc:
        app.logger.warning("[SELFHEAL] cannot inspect DB: %s", exc)
        return

    if "structures" in tables:
        return

    app.logger.warning(
        "[SELFHEAL] broken local SQLite detected: missing structures table"
    )

    if not db_path.exists():
        app.logger.warning("[SELFHEAL] DB file does not exist: %s", db_path)
        return

    safe_path = str(db_path).lower()
    if not ("instance" in db_path.parts or "local" in safe_path or "dev" in safe_path):
        app.logger.warning(
            "[SELFHEAL] refused: DB path does not look local/dev: %s", db_path
        )
        return

    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    backup_path = db_path.with_suffix(db_path.suffix + f".selfheal_backup_{timestamp}")

    try:
        shutil.copy2(db_path, backup_path)
        app.logger.warning("[SELFHEAL] backup created: %s", backup_path)

        allow_destructive = (
            os.getenv("HC_SELFHEAL_ALLOW_DESTRUCTIVE", "").strip().lower() == "true"
        )
        if not allow_destructive:
            app.logger.warning(
                "[SELFHEAL] destructive repair blocked: set HC_SELFHEAL_ALLOW_DESTRUCTIVE=true to allow"
            )
            app.logger.warning("[SELFHEAL] original DB preserved")
            return

        db.session.remove()
        db.engine.dispose()

        db_path.unlink()
        app.logger.warning("[SELFHEAL] broken DB removed: %s", db_path)

        heal_env = __import__("os").environ.copy()
        heal_env["HC_SELFHEAL_RUNNING"] = "1"

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "flask",
                "--app",
                "backend.helpchain_backend.src.app:create_app",
                "db",
                "upgrade",
            ],
            cwd=Path.cwd(),
            text=True,
            env=heal_env,
            capture_output=True,
            timeout=int(
                __import__("os").getenv("HC_SELFHEAL_MIGRATION_TIMEOUT", "300")
            ),
        )

        if result.returncode != 0:
            app.logger.error("[SELFHEAL] flask db upgrade failed: %s", result.stderr)
            if backup_path.exists() and not db_path.exists():
                shutil.copy2(backup_path, db_path)
                app.logger.warning("[SELFHEAL] backup restored after failed migration")
            return

        app.logger.warning("[SELFHEAL] local SQLite repaired successfully")

    except Exception as exc:
        app.logger.exception("[SELFHEAL] repair failed: %s", exc)


from backend.helpchain_backend.src.admin_actor import resolve_current_admin_actor
from backend.helpchain_backend.src.services.adaptive_experience import (
    adaptive_modules,
    resolve_dashboard_profile,
)
from backend.models import Structure

_INSECURE_SECRET_KEYS = {
    "dev-only-change-me",
    "development",
    "development-secret",
    "test",
    "testing",
    "secret",
}


def _validate_production_security_config(app, env_name: str) -> None:
    if env_name not in ("prod", "production"):
        return

    secret = str(app.config.get("SECRET_KEY") or "").strip()
    if len(secret) < 32 or secret.lower() in _INSECURE_SECRET_KEYS:
        raise RuntimeError("Production SECRET_KEY is missing or invalid")
    flask_debug = os.getenv("FLASK_DEBUG", "").strip().lower()
    if flask_debug in {"true", "1", "yes", "on"}:
        raise RuntimeError("DEBUG must be disabled in production")
    if bool(app.config.get("DEBUG")) or bool(app.debug):
        raise RuntimeError("DEBUG must be disabled in production")


def create_app(config_object=None) -> Flask:
    """
    Single source of truth for app factory.
    Uses root-level /templates and /static as the template/static folders.
    """
    base_dir = BASE_DIR
    root_templates = os.path.abspath(
        os.path.join(base_dir, "..", "..", "..", "templates")
    )
    root_static = os.path.abspath(os.path.join(base_dir, "..", "..", "..", "static"))
    root_translations = os.path.abspath(
        os.path.join(base_dir, "..", "..", "..", "translations")
    )

    app = Flask(
        __name__,
        instance_relative_config=True,
        template_folder=root_templates,
        static_folder=root_static,
    )

    trace_log_path = os.getenv("HC_LOCAL_TRACE_LOG", "").strip()
    if trace_log_path and not app.extensions.get("hc_local_trace_logging"):
        trace_handler = logging.FileHandler(trace_log_path, encoding="utf-8")
        trace_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
        trace_handler.setLevel(logging.INFO)
        app.logger.addHandler(trace_handler)
        app.logger.setLevel(logging.INFO)
        werkzeug_logger = logging.getLogger("werkzeug")
        werkzeug_logger.addHandler(trace_handler)
        werkzeug_logger.setLevel(logging.INFO)

        @app.after_request
        def _log_local_request(response):
            app.logger.info(
                "LOCAL_HTTP method=%s path=%s status=%s",
                request.method,
                request.path,
                response.status_code,
            )
            return response

        app.extensions["hc_local_trace_logging"] = True
    try:
        from backend.core.tenant import current_structure_id
    except ModuleNotFoundError:
        from core.tenant import current_structure_id

    # Config: caller overrides, then Config class, then env defaults
    loaded_dotenv_paths = _load_runtime_dotenv()
    if isinstance(config_object, dict):
        app.config.update(config_object)
    try:
        from .config import Config as _Cfg
        from .config import DevConfig, ProdConfig

        env_name = (
            os.getenv("FLASK_CONFIG")
            or os.getenv("APP_ENV")
            or os.getenv("FLASK_ENV")
            or ""
        ).lower()
        if config_object and not isinstance(config_object, dict):
            app.config.from_object(config_object)
        elif env_name in ("prod", "production"):
            app.config.from_object(ProdConfig)
        elif env_name in ("dev", "development"):
            app.config.from_object(DevConfig)
        else:
            app.config.from_object(_Cfg)
    except Exception:
        pass

    _validate_production_security_config(app, env_name)

    app.config["DEMO_MODE"] = (
        str(app.config.get("DEMO_MODE", os.getenv("DEMO_MODE", "false"))).lower()
        == "true"
    )
    app.config["DEMO_SCENARIO"] = (
        os.getenv("DEMO_SCENARIO", "pilot_ccas").strip().lower()
    )

    explicit_require_admin_mfa = isinstance(config_object, dict) and (
        "REQUIRE_ADMIN_MFA" in config_object
    )
    if explicit_require_admin_mfa:
        app.config["REQUIRE_ADMIN_MFA"] = bool(app.config.get("REQUIRE_ADMIN_MFA"))
    elif app.config.get("TESTING"):
        app.config["REQUIRE_ADMIN_MFA"] = True
    else:
        app.config["REQUIRE_ADMIN_MFA"] = (
            os.getenv("REQUIRE_ADMIN_MFA", "true").lower() == "true"
        )

    if not app.config.get("ADMIN_MFA_STEPUP_TTL_SECONDS"):
        app.config["ADMIN_MFA_STEPUP_TTL_SECONDS"] = int(
            os.getenv("ADMIN_MFA_STEPUP_TTL_SECONDS", "600")
        )
    if env_name in ("prod", "production") and not app.config.get(
        "REQUIRE_ADMIN_MFA", True
    ):
        raise RuntimeError("MFA cannot be disabled in production")

    # Local/dev safety: if tenant fallback is not explicitly configured,
    # keep default tenant enabled outside production.
    if env_name not in ("prod", "production"):
        if os.getenv("ALLOW_DEFAULT_TENANT_FALLBACK") is None:
            app.config["ALLOW_DEFAULT_TENANT_FALLBACK"] = True

    if env_name in ("prod", "production") and app.config.get(
        "VOLUNTEER_DEV_BYPASS_ENABLED"
    ):
        app.logger.warning(
            "[SECURITY] Forcing VOLUNTEER_DEV_BYPASS_ENABLED=False in production"
        )
        app.config["VOLUNTEER_DEV_BYPASS_ENABLED"] = False
        app.config["VOLUNTEER_DEV_BYPASS_EMAIL"] = ""

    app.logger.info(
        "[ENV] PUBLIC_BASE_URL=%r | TRUST_PROXY_HEADERS=%r",
        os.getenv("PUBLIC_BASE_URL"),
        os.getenv("TRUST_PROXY_HEADERS"),
    )

    # Dev safety: if someone has SESSION_COOKIE_SECURE=1 in their environment but
    # is serving locally over plain HTTP, session cookies won't be sent and CSRF
    # will fail with "CSRF session token is missing".
    if app.debug or app.config.get("DEBUG"):
        app.config["SESSION_COOKIE_SECURE"] = False
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_PERMANENT"] = False

    app.config["PROPAGATE_EXCEPTIONS"] = env_name not in ("prod", "production")
    app.config.setdefault("SQLALCHEMY_TRACK_MODIFICATIONS", False)
    app.config.setdefault("BABEL_TRANSLATION_DIRECTORIES", root_translations)
    app.config.setdefault("SUPPORTED_LOCALES", list(SUPPORTED_LOCALES))
    # FR-first: keep a single default locale across dev/prod unless explicitly overridden by env.
    app.config["BABEL_DEFAULT_LOCALE"] = os.getenv(
        "BABEL_DEFAULT_LOCALE", DEFAULT_LOCALE
    )
    app.config["BABEL_DEFAULT_TIMEZONE"] = os.getenv(
        "BABEL_DEFAULT_TIMEZONE", "Europe/Paris"
    )

    # Secrets
    if not app.config.get("SECRET_KEY"):
        secret = os.environ.get("SECRET_KEY")
        if not secret:
            _load_runtime_dotenv(override=False)
            secret = os.environ.get("SECRET_KEY")
        if not secret:
            secret = "dev-only-change-me"
            app.logger.warning(
                "SECRET_KEY missing. Using DEV fallback. Set SECRET_KEY via env/instance config."
            )
        app.config["SECRET_KEY"] = secret
    _validate_production_security_config(app, env_name)
    app.config.setdefault(
        "JWT_SECRET_KEY", os.getenv("JWT_SECRET_KEY", app.config.get("SECRET_KEY"))
    )

    _init_sentry_if_configured(app, env_name=env_name)

    # Trust proxy headers only when explicitly enabled for reverse-proxy deployments.
    if app.config.get("TRUST_PROXY_HEADERS", False):
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=int(app.config.get("PROXY_FIX_X_FOR", 1)),
            x_proto=int(app.config.get("PROXY_FIX_X_PROTO", 1)),
            x_host=int(app.config.get("PROXY_FIX_X_HOST", 1)),
        )
        app.logger.info(
            "ProxyFix enabled x_for=%s x_proto=%s x_host=%s",
            app.config.get("PROXY_FIX_X_FOR", 1),
            app.config.get("PROXY_FIX_X_PROTO", 1),
            app.config.get("PROXY_FIX_X_HOST", 1),
        )
    else:
        app.logger.info("ProxyFix disabled (TRUST_PROXY_HEADERS=false)")

    if app.debug or app.config.get("DEBUG"):
        try:
            app.logger.info(
                "DEV cookies: SESSION_COOKIE_SECURE=%s SESSION_COOKIE_SAMESITE=%s",
                app.config.get("SESSION_COOKIE_SECURE"),
                app.config.get("SESSION_COOKIE_SAMESITE"),
            )
        except Exception:
            pass

    # Web push (VAPID) defaults
    app.config.setdefault("VAPID_PUBLIC_KEY", os.getenv("VAPID_PUBLIC_KEY"))
    app.config.setdefault("VAPID_PRIVATE_KEY", os.getenv("VAPID_PRIVATE_KEY"))
    app.config.setdefault(
        "VAPID_SUBJECT", os.getenv("VAPID_SUBJECT", "mailto:admin@example.com")
    )

    def _env_bool(name: str, default: bool) -> bool:
        raw = os.getenv(name)
        if raw is None:
            return default
        return str(raw).strip().lower() in ("true", "1", "yes", "on")

    def _env_str(name: str) -> str:
        return (os.getenv(name) or "").strip()

    # Parent school mail stays disabled until explicitly enabled with a public
    # HTTPS portal URL and a recipient allowlist. No production defaults.
    app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = _env_bool(
        "PARENT_COMMUNICATION_EMAIL_ENABLED", False
    )
    app.config["PARENT_COMMUNICATION_SELF_SERVICE_ENABLED"] = _env_bool(
        "PARENT_COMMUNICATION_SELF_SERVICE_ENABLED", False
    )
    app.config["PARENT_COMMUNICATION_PUBLIC_URL"] = _env_str(
        "PARENT_COMMUNICATION_PUBLIC_URL"
    )
    app.config["PARENT_COMMUNICATION_EMAIL_ALLOWLIST"] = _env_str(
        "PARENT_COMMUNICATION_EMAIL_ALLOWLIST"
    )

    # Re-sync MAIL_* from the resolved runtime environment so Flask-Mail gets the
    # same values regardless of where create_app() was launched from.
    # Important for local demo flow: do not silently fall back to Mailtrap.
    mail_server_raw = _env_str("MAIL_SERVER")
    mail_port_raw = _env_str("MAIL_PORT")
    mail_username_raw = _env_str("MAIL_USERNAME")
    mail_password_raw = _env_str("MAIL_PASSWORD")
    mail_default_sender_raw = _env_str("MAIL_DEFAULT_SENDER")

    app.config["MAIL_SERVER"] = mail_server_raw or None
    try:
        app.config["MAIL_PORT"] = int(mail_port_raw) if mail_port_raw else None
    except Exception:
        app.config["MAIL_PORT"] = None
    app.config["MAIL_USE_SSL"] = _env_bool("MAIL_USE_SSL", False)
    app.config["MAIL_USE_TLS"] = _env_bool("MAIL_USE_TLS", False)
    app.config["MAIL_USERNAME"] = mail_username_raw
    app.config["MAIL_PASSWORD"] = mail_password_raw
    app.config["MAIL_DEFAULT_SENDER"] = (
        mail_default_sender_raw or "contact@helpchain.live"
    )

    missing_mail_keys = [
        key
        for key, present in (
            ("MAIL_SERVER", bool(app.config.get("MAIL_SERVER"))),
            ("MAIL_PORT", bool(app.config.get("MAIL_PORT"))),
            ("MAIL_USERNAME", bool(app.config.get("MAIL_USERNAME"))),
            ("MAIL_PASSWORD", bool(app.config.get("MAIL_PASSWORD"))),
            ("MAIL_DEFAULT_SENDER", bool(app.config.get("MAIL_DEFAULT_SENDER"))),
        )
        if not present
    ]
    if missing_mail_keys:
        app.logger.error(
            "[ENV] mail config missing for local/runtime SMTP: %s",
            ", ".join(missing_mail_keys),
        )

    app.logger.info(
        "[ENV] dotenv files loaded=%s | MAIL_SERVER=%r | MAIL_PORT=%r | MAIL_USE_SSL=%s | MAIL_USE_TLS=%s | MAIL_USERNAME=%r | MAIL_PASSWORD_SET=%s | MAIL_DEFAULT_SENDER=%r",
        loaded_dotenv_paths or [],
        app.config.get("MAIL_SERVER"),
        app.config.get("MAIL_PORT"),
        app.config.get("MAIL_USE_SSL"),
        app.config.get("MAIL_USE_TLS"),
        app.config.get("MAIL_USERNAME"),
        bool(app.config.get("MAIL_PASSWORD")),
        app.config.get("MAIL_DEFAULT_SENDER"),
    )

    engine_options = dict(app.config.get("SQLALCHEMY_ENGINE_OPTIONS") or {})
    engine_options.setdefault("hide_parameters", True)
    if str(app.config.get("SQLALCHEMY_DATABASE_URI") or "").startswith(
        ("postgresql://", "postgresql+")
    ):
        # Avoid reusing connections closed by a database restart or failover.
        engine_options.setdefault("pool_pre_ping", True)
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = engine_options

    # DB + Migrate
    db.init_app(app)
    migrate.init_app(app, db, directory="migrations")

    from backend.system_checks import check_database_integrity
    from backend.system_guard import ensure_default_structure

    with app.app_context():
        maybe_self_heal_local_sqlite(app, db)

        if not app.config.get("TESTING", False) and app.config.get(
            "HC_AUTO_HEAL_DEFAULT_STRUCTURE", True
        ):
            ensure_default_structure()
        if not app.config.get("TESTING", False):
            check_database_integrity()

    # Mail (Flask-Mail): used by backend.tasks.send_email_task via backend.mail_service
    mail.init_app(app)
    if app.debug or app.config.get("DEBUG"):
        _install_slow_sql_logger(app)

    # i18n (Babel)
    babel.init_app(app, locale_selector=_locale_selector)

    # CSRF for browser forms (JWT APIs are exempted per-blueprint)
    csrf.init_app(app)
    limiter.init_app(app)

    from .routes.ecole_customer_intake import register_customer_intake

    register_customer_intake(app, limiter)

    @app.before_request
    def _relax_secure_cookie_for_local_http():
        host = (request.host or "").split(":", 1)[0].strip().lower()
        if host not in {"127.0.0.1", "localhost"}:
            return None
        if request.is_secure:
            return None
        if app.config.get("SESSION_COOKIE_SECURE"):
            app.logger.warning(
                "[DEV] disabling SESSION_COOKIE_SECURE for local HTTP host=%s",
                host,
            )
            app.config["SESSION_COOKIE_SECURE"] = False
        return None

    @app.after_request
    def add_content_language_header(resp):
        # Surface the resolved locale for debugging and intermediaries.
        try:
            resp.headers["Content-Language"] = str(babel_get_locale())
        except Exception:
            pass
        return resp

    @app.after_request
    def track_audience_page_view_feed(resp):
        try:
            from .services.audience_feed import (
                should_track_audience_page_view,
                track_audience_page_view,
            )

            if should_track_audience_page_view(
                request.path,
                request.method,
                int(getattr(resp, "status_code", 500) or 500),
            ):
                track_audience_page_view()
        except Exception as exc:
            try:
                app.logger.info("Audience feed skipped: %s", exc)
            except Exception:
                pass
        return resp

    # Ensure models are imported so Alembic sees them
    with app.app_context():
        # backend.models was already loaded by the AdminUser import above.
        # Load the src compatibility exports to register remaining models.
        import backend.helpchain_backend.src.models  # noqa: F401

        from .models.audit_guard import install_admin_audit_append_only_guard
        from .services.risk_engine import register_request_risk_hooks

        install_admin_audit_append_only_guard()
        register_request_risk_hooks()

    # CSRF helper for Jinja (if templates call {{ csrf_token() }})
    app.jinja_env.globals["csrf_token"] = generate_csrf
    app.jinja_env.globals["get_locale"] = babel_get_locale

    @app.template_filter("from_json")
    def from_json_filter(value):
        if not value:
            return []
        try:
            return json.loads(value)
        except Exception:
            return []

    @app.template_filter("format_datetime_fr")
    def format_datetime_fr(value, style: str = "datetime"):
        if not value:
            return "—"
        try:
            if isinstance(value, str):
                raw_value = value.strip()
                if not raw_value:
                    return "—"
                value = datetime.fromisoformat(raw_value.replace("Z", "+00:00"))
            if not isinstance(value, datetime):
                return str(value)
            if value.tzinfo is None:
                value = value.replace(tzinfo=UTC)
            local_dt = value.astimezone(PARIS_TZ)
            style_key = (style or "datetime").strip().lower()
            month_names = (
                "janvier",
                "février",
                "mars",
                "avril",
                "mai",
                "juin",
                "juillet",
                "août",
                "septembre",
                "octobre",
                "novembre",
                "décembre",
            )
            date_label = (
                f"{local_dt.day} {month_names[local_dt.month - 1]} {local_dt.year}"
            )
            if style_key == "date":
                return date_label
            if style_key == "time":
                return local_dt.strftime("%H:%M")
            return f"{date_label} · {local_dt:%H:%M}"
        except Exception:
            return str(value)

    def db_t(
        key: str,
        default: str | None = None,
        locale: str | None = None,
        domain: str | None = None,
    ) -> str:
        """
        DB translation override helper for templates.
        Usage:
          {{ t("submit_request") }}
          {{ t("submit_request", "Soumettre") }}
        """
        k = (key or "").strip()
        if not k:
            return ""

        loc = (locale or str(babel_get_locale()) or DEFAULT_LOCALE).strip().lower()
        loc_short = loc.split("-")[0]

        # Request-local cache to avoid repeated DB lookups.
        cache = getattr(g, "_ui_tr_cache", None)
        if cache is None:
            cache = {}
            g._ui_tr_cache = cache
        cache_key = f"{loc}|{k}"
        if cache_key in cache:
            return cache[cache_key]

        text = None
        try:
            try:
                from backend.models import UiTranslation
            except ModuleNotFoundError:
                from models import UiTranslation

            row = (
                UiTranslation.query.filter_by(key=k, locale=loc, is_active=True).first()
                or UiTranslation.query.filter_by(
                    key=k, locale=loc_short, is_active=True
                ).first()
            )
            if row and row.text:
                text = row.text
        except Exception:
            # Fail-open: never break page rendering because of i18n DB issue.
            text = None

        if not text:
            gettext_text = babel_gettext(k) or ""
            missing_gettext = (not gettext_text) or (gettext_text == k)
            if missing_gettext:
                fallback = default or k
                _log_l10n_missing_once(
                    locale=loc,
                    key=k,
                    domain=domain,
                    fallback=fallback,
                )
                text = fallback
            else:
                text = gettext_text
        cache[cache_key] = text
        return text

    app.jinja_env.globals["t"] = db_t

    # Login manager (admin UI)
    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = "admin.admin_login"
    login_manager.login_message = None

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return db.session.get(AdminUser, int(user_id))
        except Exception:
            return None

    @app.before_request
    def inject_structure_context():
        if (
            request.path.startswith("/admin")
            or request.path.startswith("/static/")
            or request.path.startswith("/favicon")
        ):
            return

        try:
            current_structure_id()
        except RuntimeError as exc:
            if str(exc) != "Tenant resolution failed: fallback disabled":
                raise
            app.logger.debug(
                "[TENANT] No ambient tenant; route must enforce its own scope."
            )
        except (OperationalError, ProgrammingError):
            try:
                app.logger.warning(
                    "[TENANT] structure resolution skipped: DB schema unavailable."
                )
            except Exception:
                pass

    # Blueprints

    # Blueprints
    try:
        from .routes.api_auth import api_auth_bp

        app.register_blueprint(api_auth_bp)
    except Exception as e:
        app.logger.info("api_auth blueprint not loaded: %s", e)

    try:
        from .routes.api import api_bp
    except Exception:
        app.logger.exception("Failed to import api blueprint")
        raise

    try:
        app.register_blueprint(api_bp, url_prefix="/api")
    except Exception:
        app.logger.exception("Failed to register api blueprint")
        raise

    try:
        from .routes.analytics import analytics_bp

        app.register_blueprint(analytics_bp)
    except Exception:
        pass

    try:
        from .routes.main import main_bp

        app.register_blueprint(main_bp)
    except Exception as e:
        app.logger.info("main blueprint not loaded: %s", e)

    try:
        from .routes.social_requests import bp as social_requests_bp

        app.register_blueprint(social_requests_bp)
    except Exception as e:
        app.logger.info("social_requests blueprint not loaded: %s", e)

    try:
        from .routes.admin import admin_bp, ops_bp

        app.register_blueprint(admin_bp)
        app.register_blueprint(ops_bp)
    except Exception as e:
        app.logger.info("admin blueprint not loaded: %s", e)

    try:
        from .routes.parent_portal import parent_admin_bp, parent_bp

        app.register_blueprint(parent_bp)
        app.register_blueprint(parent_admin_bp)
        from .routes.school_teacher_portal import teacher_bp

        app.register_blueprint(teacher_bp)
    except Exception as e:
        app.logger.info("parent communication blueprints not loaded: %s", e)

    try:
        from .routes.admin_risk import admin_risk_bp

        app.register_blueprint(admin_risk_bp)
    except Exception as e:
        app.logger.info("admin_risk blueprint not loaded: %s", e)

    try:
        from .routes.organization import org_bp

        app.register_blueprint(org_bp)
    except Exception as e:
        app.logger.info("organization blueprint not loaded: %s", e)

    try:
        from .routes.admin_map import admin_map_bp

        app.register_blueprint(admin_map_bp)
    except Exception as e:
        app.logger.info("admin_map blueprint not loaded: %s", e)

    try:
        from .routes.admin_command import admin_command_bp

        app.register_blueprint(admin_command_bp)
    except Exception as e:
        app.logger.info("admin_command blueprint not loaded: %s", e)

    try:
        from .routes.risk_map import risk_map_bp

        app.register_blueprint(risk_map_bp)
    except Exception as e:
        app.logger.info("risk_map blueprint not loaded: %s", e)

    try:
        from backend.admin.ops_api import ops_api

        app.register_blueprint(ops_api)
    except Exception as e:
        app.logger.info("ops_api blueprint not loaded: %s", e)

    # Unified Maps V1.2: backend.admin.risk_api exposes legacy duplicates for
    # /admin/risk-map and /admin/api/risk-map. The canonical admin/admin_map
    # routes above own those paths; keep this blueprint out of registration.
    # TODO: remove backend.admin.risk_api after confirming no external imports.

    # Legacy but real RBAC admin routes (roles/permissions/users management).
    # Templates already reference endpoints under the `admin_roles` namespace.
    try:
        try:
            from backend.admin_roles import admin_roles_bp
        except ModuleNotFoundError:
            from admin_roles import admin_roles_bp

        app.register_blueprint(admin_roles_bp, url_prefix="/admin/roles")
    except Exception as e:
        app.logger.info("admin_roles blueprint not loaded: %s", e)

    def _alias_endpoint(app, alias: str, target: str, rule: str):
        # Register legacy endpoint names for template compatibility.
        view = app.view_functions.get(target)
        if not view:
            app.logger.warning("[ALIAS] target missing: %s (for %s)", target, alias)
            return
        if alias in app.view_functions:
            return
        try:
            app.add_url_rule(rule, endpoint=alias, view_func=view)
        except Exception as e:
            app.logger.info("[ALIAS] failed %s -> %s (%s): %s", alias, target, rule, e)

    # --- Legacy endpoint aliases (template compatibility) ---
    _alias_endpoint(
        app, "volunteer_settings", "main.volunteer_settings", "/volunteer/settings"
    )
    _alias_endpoint(app, "achievements", "main.achievements", "/achievements")
    _alias_endpoint(app, "leaderboard", "main.leaderboard", "/leaderboard")
    _alias_endpoint(app, "my_requests", "main.my_requests", "/my-requests")
    _alias_endpoint(app, "feedback", "main.feedback", "/feedback")
    _alias_endpoint(app, "forgot_password", "main.forgot_password", "/forgot-password")
    _alias_endpoint(
        app, "volunteer_register", "main.become_volunteer", "/become_volunteer"
    )
    _alias_endpoint(
        app, "become_volunteer", "main.become_volunteer", "/become_volunteer"
    )
    _alias_endpoint(app, "video_chat", "main.video_chat", "/video-chat")
    _alias_endpoint(app, "volunteer_chat", "main.volunteer_chat", "/volunteer/chat")
    _alias_endpoint(
        app, "volunteer_reports", "main.volunteer_reports", "/volunteer/reports"
    )

    @app.get("/health/live")
    def health_live():
        """Process-only liveness check for platform probes; intentionally avoids DB I/O."""
        from datetime import UTC, datetime

        return (
            jsonify(
                {
                    "status": "ok",
                    "app": "ok",
                    "time": datetime.now(UTC).isoformat(),
                    "environment": env_name or "unknown",
                    "version": (
                        os.getenv("APP_VERSION")
                        or os.getenv("GIT_SHA")
                        or os.getenv("HEROKU_SLUG_COMMIT")
                        or ""
                    ),
                }
            ),
            200,
        )

    @app.get("/health")
    def health():
        from datetime import UTC, datetime

        payload = {
            "status": "ok",
            "app": "ok",
            "db": "ok",
            "time": datetime.now(UTC).isoformat(),
            "environment": env_name or "unknown",
            "version": (
                os.getenv("APP_VERSION")
                or os.getenv("GIT_SHA")
                or os.getenv("HEROKU_SLUG_COMMIT")
                or ""
            ),
        }
        try:
            from sqlalchemy import text

            db.session.execute(text("SELECT 1"))
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass
            payload["status"] = "error"
            payload["db"] = "error"
            return jsonify(payload), 503
        return jsonify(payload), 200

    @app.cli.command("school-files.cleanup")
    @click.option(
        "--apply",
        is_flag=True,
        default=False,
        help="Actually delete queued private objects.",
    )
    @click.option(
        "--confirm-delete",
        is_flag=True,
        default=False,
        help="Confirm irreversible R2 deletion.",
    )
    def school_files_cleanup(apply, confirm_delete):
        """School-only manual cleanup. Default is read-only dry-run."""
        if os.getenv("HC_ECOLE_STAGING") != "1":
            raise RuntimeError(
                "School file cleanup disabled outside explicitly approved school runtime"
            )
        if not apply:
            from datetime import UTC, datetime

            from .models.school_file_deletion import SchoolFileDeletion

            ready = SchoolFileDeletion.query.filter(
                SchoolFileDeletion.status.in_(("pending", "retry", "processing")),
                SchoolFileDeletion.next_attempt_at <= datetime.now(UTC),
            ).count()
            click.echo(f"DRY RUN: {ready} eligible deletion job(s); no objects deleted")
            return
        if not confirm_delete or os.getenv("SCHOOL_FILE_CLEANUP_ENABLED") != "true":
            raise RuntimeError(
                "Deletion requires --apply --confirm-delete and SCHOOL_FILE_CLEANUP_ENABLED=true"
            )
        from .services.school_file_deletions import process_school_file_deletions

        stats = process_school_file_deletions(limit=25)
        app.logger.info(
            "[SCHOOL] cleanup scanned=%s deleted=%s retried=%s",
            stats["scanned"],
            stats["deleted"],
            stats["retried"],
        )

    @app.cli.command("school-parents.retention")
    @click.option("--structure-id", type=click.IntRange(min=1), required=True)
    @click.option("--apply", is_flag=True)
    @click.option("--confirm-delete", is_flag=True)
    @click.option("--max-deletes", type=click.IntRange(1, 100), default=25)
    def school_parents_retention(structure_id, apply, confirm_delete, max_deletes):
        """School-only retention; dry-run unless explicitly authorized."""
        if os.getenv("HC_ECOLE_STAGING") != "1":
            raise click.ClickException("Retention disabled outside school runtime")
        if apply and (
            not confirm_delete or os.getenv("SCHOOL_PARENT_RETENTION_ENABLED") != "true"
        ):
            raise click.ClickException(
                "Deletion requires explicit confirmation and enabled flag"
            )
        from .services.parent_retention import purge_expired_parent_contacts

        try:
            count = purge_expired_parent_contacts(
                structure_id=structure_id, dry_run=not apply, max_deletes=max_deletes
            )
        except Exception:
            raise click.ClickException(
                "Retention refused or failed; no details logged"
            ) from None
        if apply:
            click.echo(f"Deleted {count} eligible parent contact(s)")
        else:
            click.echo(
                f"DRY RUN: {count} eligible parent contact(s); no records deleted"
            )

    @app.cli.command("notifications.process")
    def notifications_process():
        """Process pending notification jobs."""
        try:
            from backend.helpchain_backend.src.services.notification_jobs import (
                process_pending_notifications,
            )
        except Exception:
            from .services.notification_jobs import process_pending_notifications

        stats = process_pending_notifications(
            limit=int(os.getenv("NOTIFY_BATCH", "50"))
        )
        app.logger.info(
            "[NOTIFY] processed scanned=%s completed=%s requeued=%s terminal=%s",
            stats.get("scanned"),
            stats.get("sent"),
            stats.get("retried"),
            stats.get("failed"),
        )

    def _run_requests_process_sla():
        try:
            from backend.helpchain_backend.src.services.request_sla import (
                process_request_sla,
            )
        except Exception:
            from .services.request_sla import process_request_sla

        stats = process_request_sla()
        app.logger.info(
            "[SLA] processed unowned_due=%s inactive_due=%s escalation_due=%s "
            "owner_reminders=%s inactivity_reminders=%s inactivity_escalations=%s "
            "suppressed=%s errors=%s",
            stats.get("unowned_due"),
            stats.get("inactive_due"),
            stats.get("escalation_due"),
            stats.get("owner_reminders_enqueued"),
            stats.get("inactivity_reminders_enqueued"),
            stats.get("inactivity_escalations_enqueued"),
            stats.get("suppressed"),
            stats.get("errors"),
        )
        print(
            "[SLA] "
            f"unowned_due={stats.get('unowned_due', 0)} "
            f"inactive_due={stats.get('inactive_due', 0)} "
            f"escalation_due={stats.get('escalation_due', 0)} "
            f"owner_reminders={stats.get('owner_reminders_enqueued', 0)} "
            f"inactivity_reminders={stats.get('inactivity_reminders_enqueued', 0)} "
            f"inactivity_escalations={stats.get('inactivity_escalations_enqueued', 0)} "
            f"suppressed={stats.get('suppressed', 0)} "
            f"errors={stats.get('errors', 0)}"
        )

    @app.cli.command("requests.process_sla")
    def requests_process_sla():
        """Process request SLA reminders and escalations."""
        _run_requests_process_sla()

    @app.cli.command("requests.process-sla")
    def requests_process_sla_alias():
        """Process request SLA reminders and escalations."""
        _run_requests_process_sla()

    def _run_reports_daily_health():
        try:
            from backend.helpchain_backend.src.services.daily_health_report import (
                enqueue_daily_health_report,
            )
        except Exception:
            from .services.daily_health_report import enqueue_daily_health_report

        result = enqueue_daily_health_report()
        app.logger.info(
            "[REPORT] daily_health recipient_count=%s enqueued=%s errors=%s",
            result.get("recipient_count"),
            result.get("enqueued"),
            result.get("errors"),
        )
        print(
            "[REPORT] daily_health "
            f"recipient_count={result.get('recipient_count', 0)} "
            f"enqueued={result.get('enqueued', 0)} "
            f"errors={result.get('errors', 0)}"
        )

    @app.cli.command("reports.daily_health")
    def reports_daily_health():
        """Generate and enqueue the daily health report."""
        _run_reports_daily_health()

    @app.cli.command("reports.daily-health")
    def reports_daily_health_alias():
        """Generate and enqueue the daily health report."""
        _run_reports_daily_health()

    @app.errorhandler(403)
    def forbidden(e):
        try:
            from flask import jsonify, render_template, request
            from flask_login import current_user
        except Exception:
            return "Forbidden", 403

        if (
            request.path.startswith("/api/")
            or request.accept_mimetypes.best == "application/json"
        ):
            return jsonify({"ok": False, "error": "forbidden"}), 403

        role = None
        try:
            role = getattr(current_user, "role", None)
        except Exception:
            role = None

        return render_template("errors/403.html", role=role), 403

    @app.errorhandler(409)
    def conflict(e):
        """Give operators a safe way back from an invalid operational action."""
        return (
            """<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Action impossible - HelpChain</title>
  <style>
    body{margin:0;padding:48px 24px;background:#f4f8fc;color:#17345f;font-family:Arial,sans-serif}
    main{max-width:680px;margin:8vh auto;padding:36px;border:1px solid #d7e3f1;border-radius:20px;background:#fff;box-shadow:0 16px 40px rgba(23,52,95,.12)}
    h1{margin-top:0;font-size:32px} p{font-size:18px;line-height:1.55;color:#526b8d}
    button{border:0;border-radius:10px;padding:12px 20px;background:#17345f;color:#fff;font-size:16px;font-weight:700;cursor:pointer}
  </style>
</head>
<body><main>
  <h1>Action impossible</h1>
  <p>Le professionnel sélectionné n’est pas disponible pour cette demande ou n’appartient pas à la même structure. Aucun changement n’a été enregistré.</p>
  <button type="button" onclick="history.length > 1 ? history.back() : location.href='/dashboard'">Retour</button>
</main></body></html>""",
            409,
        )

    @app.errorhandler(404)
    def not_found(e):
        # Keep privacy semantics (404) but give volunteers a human fallback page.
        try:
            path = request.path or ""
        except Exception:
            path = ""

        app.logger.warning("404 Not Found: %s", path)
        try:
            from flask import g as _g

            _g.hc_protected_404 = path.startswith("/ops") or path.startswith("/admin")
        except Exception:
            pass

        if path.startswith("/api/"):
            resp = make_response(
                jsonify(
                    {
                        "error": "Not Found",
                        "message": "The requested resource was not found",
                        "status_code": 404,
                    }
                ),
                404,
            )
            if app.config.get("TESTING", False):
                resp.headers["X-Error-Logged"] = "1"
            return resp

        if path.startswith("/volunteer/"):
            resp = make_response(render_template("volunteer_404.html"), 404)
            if app.config.get("TESTING", False):
                resp.headers["X-Error-Logged"] = "1"
            return resp

        # If a global 404 template doesn't exist, fall back to Flask's default.
        try:
            resp = make_response(render_template("404.html"), 404)
            if app.config.get("TESTING", False):
                resp.headers["X-Error-Logged"] = "1"
            return resp
        except Exception:
            resp = make_response(e, 404)
            if app.config.get("TESTING", False):
                resp.headers["X-Error-Logged"] = "1"
            return resp

    # Status helpers for templates
    @app.context_processor
    def inject_status_helpers():
        def status_meta(s: str):
            key = normalize_request_status(s)
            return REQUEST_STATUS_META.get(
                key,
                {
                    "label": key or "—",
                    "icon": "bi-question-circle",
                    "badge_class": "badge bg-light text-dark",
                },
            )

        def professional_lead_status_meta(status: str | None):
            key = (status or "").strip().lower() or "new"
            return {
                "new": {
                    "label": "new",
                    "badge_class": "badge text-bg-primary",
                },
                "imported": {
                    "label": "imported",
                    "badge_class": "badge text-bg-secondary",
                },
                "contacted": {
                    "label": "contacted",
                    "badge_class": "badge text-bg-info text-dark",
                },
                "qualified": {
                    "label": "qualified",
                    "badge_class": "badge text-bg-success",
                },
                "rejected": {
                    "label": "rejected",
                    "badge_class": "badge text-bg-secondary",
                },
                "demo_scheduled": {
                    "label": "demo_scheduled",
                    "badge_class": "badge text-bg-primary",
                },
                "pilot_discussion": {
                    "label": "pilot_discussion",
                    "badge_class": "badge text-bg-info text-dark",
                },
                "closed": {
                    "label": "closed",
                    "badge_class": "badge text-bg-success",
                },
                "invalid": {
                    "label": "invalid",
                    "badge_class": "badge text-bg-warning text-dark",
                },
                "spam": {
                    "label": "spam",
                    "badge_class": "badge text-bg-danger",
                },
            }.get(
                key,
                {
                    "label": key or "unknown",
                    "badge_class": "badge text-bg-light border",
                },
            )

        return {
            "REQUEST_STATUS_META": REQUEST_STATUS_META,
            "REQUEST_STATUS_ORDER": REQUEST_STATUS_ORDER,
            "status_meta": status_meta,
            "professional_lead_status_meta": professional_lead_status_meta,
        }

    add_security_headers(app)

    @app.context_processor
    def inject_config_flags():
        try:
            from flask import current_app as _ca

            try:
                from .models import ProAccessRequest as _PAR  # type: ignore

                _pro_access_available = _PAR is not None
            except Exception:
                _pro_access_available = False

            return {
                "VOLUNTEER_DEV_BYPASS_ENABLED": _ca.config.get(
                    "VOLUNTEER_DEV_BYPASS_ENABLED"
                ),
                "VOLUNTEER_DEV_BYPASS_EMAIL": _ca.config.get(
                    "VOLUNTEER_DEV_BYPASS_EMAIL"
                ),
                "HC_PRO_ACCESS_AVAILABLE": _pro_access_available,
                "HC_TURNSTILE_ENABLED": _ca.config.get("HC_TURNSTILE_ENABLED", False),
                "HC_TURNSTILE_SITE_KEY": _ca.config.get("HC_TURNSTILE_SITE_KEY", ""),
            }
        except Exception:
            return {}

    @app.context_processor
    def inject_analytics():
        try:
            from flask import current_app as _ca

            return {
                "PLAUSIBLE_ENABLED": _ca.config.get("PLAUSIBLE_ENABLED", False),
                "PLAUSIBLE_DOMAIN": _ca.config.get("PLAUSIBLE_DOMAIN", ""),
                "PLAUSIBLE_SCRIPT_URL": _ca.config.get("PLAUSIBLE_SCRIPT_URL", ""),
                "PLAUSIBLE_API_HOST": _ca.config.get("PLAUSIBLE_API_HOST", ""),
            }
        except Exception:
            return {
                "PLAUSIBLE_ENABLED": False,
                "PLAUSIBLE_DOMAIN": "",
                "PLAUSIBLE_SCRIPT_URL": "",
                "PLAUSIBLE_API_HOST": "",
            }

    @app.context_processor
    def inject_unread_notification_count():
        """
        Expose volunteer notification counters + preview globally.
        Only computed when a volunteer is logged in.
        """
        try:
            vid = session.get("volunteer_id")
            # keep backward compatibility with existing session flag, but don't require it
            if not vid:
                return {
                    "unread_volunteer_notifs": 0,
                    "VOLUNTEER_UNREAD_NOTIF_COUNT": 0,
                    "volunteer_notif_preview": [],
                }

            try:
                from backend.models import Notification
            except ModuleNotFoundError:
                from models import Notification

            cnt = Notification.query.filter_by(volunteer_id=vid, is_read=False).count()
            preview_rows = (
                Notification.query.filter_by(volunteer_id=vid)
                .order_by(Notification.created_at.desc())
                .limit(10)
                .all()
            )
            preview = [
                {
                    "id": n.id,
                    "title": (n.title or "").strip(),
                    "body": (n.body or "").strip(),
                    "request_id": getattr(n, "request_id", None),
                    "is_unread": not bool(getattr(n, "is_read", False)),
                }
                for n in preview_rows
            ]
            return {
                "unread_volunteer_notifs": cnt,
                "VOLUNTEER_UNREAD_NOTIF_COUNT": cnt,  # legacy template var
                "volunteer_notif_preview": preview,
            }
        except Exception:
            return {
                "unread_volunteer_notifs": 0,
                "VOLUNTEER_UNREAD_NOTIF_COUNT": 0,
                "volunteer_notif_preview": [],
            }

    # --- Proposal Engine V1 route ---
    @app.get("/admin/proposal/<int:lead_id>")
    def proposal_engine_v1(lead_id):
        from datetime import datetime

        from flask import abort, render_template_string
        from sqlalchemy import inspect
        from sqlalchemy import text as sa_text

        from backend.extensions import db

        from .admin_actor import resolve_current_admin_actor
        from .admin_policies import can_access_professional_leads

        if not can_access_professional_leads(resolve_current_admin_actor()):
            abort(404)

        inspector = inspect(db.engine)
        lead_table = None

        tables = inspector.get_table_names()

        if "professional_leads" in tables:
            lead_table = "professional_leads"
        else:
            for table in tables:
                low = table.lower()
                if "lead" in low and "activities" not in low:
                    lead_table = table
                    break
            if not lead_table:
                for table in tables:
                    low = table.lower()
                    if "access_request" in low:
                        lead_table = table
                        break

        if not lead_table:
            abort(404)

        row = (
            db.session.execute(
                sa_text(f"SELECT * FROM {lead_table} WHERE id = :id"),
                {"id": lead_id},
            )
            .mappings()
            .first()
        )

        if not row:
            abort(404)

        def pick(*names, default=""):
            for name in names:
                value = row.get(name)
                if value not in (None, ""):
                    return value
            return default

        org = pick(
            "organization",
            "organisation",
            "organization_name",
            "company",
            "structure_name",
            default="Structure partenaire",
        )
        contact = pick(
            "contact_name",
            "name",
            "full_name",
            "profession",
            "role",
            default="Contact professionnel",
        )
        email = pick("email", "contact_email", default="EUR")
        city = pick("city", "ville", default="France")
        status = pick("status", "stage", default="pilot")
        notes = pick(
            "notes",
            "message",
            default="Besoin identifie : structurer le suivi, la qualification et la coordination operationnelle.",
        )
        value = pick("estimated_value", "value", "amount", "mrr", default="490")

        return render_template_string(
            """
<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<title>Proposition HelpChain - {{ org }}</title>
<style>
body{font-family:Arial,sans-serif;background:#f4f7fb;color:#10233f;margin:0;padding:32px}
.page{max-width:880px;margin:0 auto;background:white;border:1px solid #d8e2ef;border-radius:18px;padding:42px;box-shadow:0 20px 60px rgba(15,35,65,.12)}
.top{display:flex;justify-content:space-between;border-bottom:2px solid #e5edf7;padding-bottom:24px;margin-bottom:28px}
.brandline{display:flex;align-items:center;gap:12px;margin-bottom:14px}
.brandline img{width:46px;height:46px}
.brandname{font-size:20px;font-weight:900;color:#163a63}
.brandtag{font-size:12px;text-transform:uppercase;letter-spacing:.12em;color:#4f6f96;font-weight:800}
h1{font-size:34px;margin:8px 0 0;line-height:1.08}
h2{margin-top:30px;font-size:20px;color:#14365f}
.muted{color:#63758f}
.pill{display:inline-block;padding:7px 12px;border-radius:999px;background:#edf5ff;border:1px solid #ccddf2;font-weight:700;font-size:13px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:22px 0}
.card{border:1px solid #d8e2ef;border-radius:14px;padding:16px;background:#fbfdff}
.label{text-transform:uppercase;letter-spacing:.08em;color:#60728d;font-size:12px;font-weight:800}
.value{font-size:18px;font-weight:800;margin-top:6px}
.price{font-size:34px;font-weight:900;color:#0f766e}
ul{line-height:1.75}
.cta{margin-top:32px;padding:20px;border-radius:16px;background:linear-gradient(135deg,#eef6ff,#f7fbff);border:1px solid #cfe0f4}
.actions{max-width:880px;margin:18px auto 0;display:flex;justify-content:flex-end;gap:10px}
button,a{display:inline-flex;align-items:center;justify-content:center;border:1px solid #cbd8ea;background:white;color:#12365f;padding:12px 16px;border-radius:12px;font-weight:800;text-decoration:none;cursor:pointer}
.primary{background:#245bd8;border-color:#245bd8;color:white}
@media print{body{background:white;padding:0}.page{box-shadow:none;border:none;border-radius:0}.actions{display:none}}
</style>
</head>
<body>
<div class="page">
  <div class="top">
    <div>
      <div class="brandline">
        <img src="/static/img/hc-logo-mark.svg" alt="HelpChain logo">
        <div>
          <div class="brandname">HelpChain</div>
          <div class="brandtag">Infrastructure de coordination sociale</div>
        </div>
      </div>
      <h1>Proposition de deploiement pilote</h1>
      <p class="muted">Pour {{ org }}</p>
    </div>
    <div>
      <span class="pill">Offre pilote</span>
      <p class="muted">{{ today }}</p>
    </div>
  </div>

  <h2>Structure concernee</h2>
  <div class="grid">
    <div class="card"><div class="label">Organisation</div><div class="value">{{ org }}</div></div>
    <div class="card"><div class="label">Contact</div><div class="value">{{ contact }}</div></div>
    <div class="card"><div class="label">Ville</div><div class="value">{{ city }}</div></div>
    <div class="card"><div class="label">E-mail</div><div class="value">{{ email }}</div></div>
  </div>

  <h2>Contexte identifie</h2>
  <p>{{ notes }}</p>

  <h2>Objectif du pilote</h2>
  <p>Centraliser les demandes, qualifier les situations, suivre les actions, securiser les acces et piloter les indicateurs cles.</p>

  <h2>Perimetre inclus</h2>
  <ul>
    <li>Entree structuree des demandes et qualification initiale.</li>
    <li>Suivi operationnel des situations, statuts et priorites.</li>
    <li>Tableau de bord de pilotage pour les equipes habilitees.</li>
    <li>Tracabilite des actions sensibles et connexions administratives.</li>
    <li>Accompagnement au cadrage et la prise en main.</li>
  </ul>

  <h2>Conditions proposees</h2>
  <div class="grid">
    <div class="card"><div class="label">DurEURe pilote</div><div class="value">60 jours</div></div>
    <div class="card"><div class="label">Tarif mensuel pilote</div><div class="price">{{ value }} EUR</div></div>
    <div class="card"><div class="label">Frais de mise en route</div><div class="value">Offerts pendant la phase pilote</div></div>
    <div class="card"><div class="label">etape actuelle</div><div class="value">{{ status }}</div></div>
  </div>

  <div class="cta">
    <h2>Prochaine etape proposee</h2>
    <p>Valider le perimetre du pilote, identifier un referent operationnel et planifier une reunion de lancement de 30 minutes.</p>
  </div>
</div>

<div class="actions">
  <a href="/admin/revenue">Retour Revenue</a>
  <button type="button" data-proposal-print class="primary">Imprimer / Enregistrer PDF</button>
</div>
<script defer src="/static/js/proposal-print.js"></script>
</body>
</html>
""",
            org=org,
            contact=contact,
            email=email,
            city=city,
            status=status,
            notes=notes,
            value=value,
            today=datetime.now().strftime("%d/%m/%Y"),
        )

    # --- Proposal Engine Clean V2 ---
    @app.get("/admin/proposal-clean/<int:lead_id>")
    def proposal_engine_clean_v2(lead_id):
        from datetime import datetime

        from flask import abort, render_template_string
        from sqlalchemy import inspect
        from sqlalchemy import text as sa_text

        from backend.extensions import db

        from .admin_actor import resolve_current_admin_actor
        from .admin_policies import can_access_professional_leads

        if not can_access_professional_leads(resolve_current_admin_actor()):
            abort(404)

        inspector = inspect(db.engine)
        tables = inspector.get_table_names()
        lead_table = "professional_leads" if "professional_leads" in tables else None

        if not lead_table:
            abort(404)

        row = (
            db.session.execute(
                sa_text("SELECT * FROM professional_leads WHERE id = :id"),
                {"id": lead_id},
            )
            .mappings()
            .first()
        )

        if not row:
            abort(404)

        def pick(*names, default=""):
            for name in names:
                value = row.get(name)
                if value not in (None, ""):
                    return value
            return default

        org = pick("organization", default="Structure partenaire")
        contact = pick("full_name", "profession", default="Contact professionnel")
        email = pick("email", default="EUR")
        city = pick("city", default="France")
        status = pick("status", default="pilote")
        value = pick("estimated_value", "value", "amount", "mrr", default="490")
        notes = pick(
            "notes",
            "message",
            default="Besoin identifie : structurer le suivi, la qualification et la coordination operationnelle.",
        )
        notes = notes.replace("Demo Paris Elite EUR", "Demo Paris Elite EUR")

        return render_template_string(
            """
<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<title>Proposition HelpChain - {{ org }}</title>
<style>
body{font-family:Arial,sans-serif;background:#f4f7fb;color:#10233f;margin:0;padding:32px}
.page{max-width:880px;margin:0 auto;background:white;border:1px solid #d8e2ef;border-radius:18px;padding:42px;box-shadow:0 20px 60px rgba(15,35,65,.12)}
.top{display:flex;justify-content:space-between;border-bottom:2px solid #e5edf7;padding-bottom:24px;margin-bottom:28px}
.brandline{display:flex;align-items:center;gap:12px;margin-bottom:14px}
.brandline img{width:46px;height:46px}
.brandname{font-size:20px;font-weight:900;color:#163a63}
.brandtag{font-size:12px;text-transform:uppercase;letter-spacing:.12em;color:#4f6f96;font-weight:800}
h1{font-size:34px;margin:8px 0 0;line-height:1.08}
h2{margin-top:30px;font-size:20px;color:#14365f}
.muted{color:#63758f}
.pill{display:inline-block;padding:7px 12px;border-radius:999px;background:#edf5ff;border:1px solid #ccddf2;font-weight:700;font-size:13px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:22px 0}
.card{border:1px solid #d8e2ef;border-radius:14px;padding:16px;background:#fbfdff}
.label{text-transform:uppercase;letter-spacing:.08em;color:#60728d;font-size:12px;font-weight:800}
.value{font-size:18px;font-weight:800;margin-top:6px}
.price{font-size:34px;font-weight:900;color:#0f766e}
ul{line-height:1.75}
.cta{margin-top:32px;padding:20px;border-radius:16px;background:linear-gradient(135deg,#eef6ff,#f7fbff);border:1px solid #cfe0f4}
.actions{max-width:880px;margin:18px auto 0;display:flex;justify-content:flex-end;gap:10px}
button,a{display:inline-flex;align-items:center;justify-content:center;border:1px solid #cbd8ea;background:white;color:#12365f;padding:12px 16px;border-radius:12px;font-weight:800;text-decoration:none;cursor:pointer}
.primary{background:#245bd8;border-color:#245bd8;color:white}
@media print{body{background:white;padding:0}.page{box-shadow:none;border:none;border-radius:0}.actions{display:none}}
</style>
</head>
<body>
<div class="page">
  <div class="top">
    <div>
      <div class="brandline">
        <img src="/static/img/hc-logo-mark.svg" alt="HelpChain logo">
        <div>
          <div class="brandname">HelpChain</div>
          <div class="brandtag">Infrastructure de coordination sociale</div>
        </div>
      </div>
      <h1>Proposition de deploiement pilote</h1>
      <p class="muted">Pour {{ org }}</p>
    </div>
    <div>
      <span class="pill">Offre pilote</span>
      <p class="muted">{{ today }}</p>
    </div>
  </div>

  <h2>Structure concernee</h2>
  <div class="grid">
    <div class="card"><div class="label">Organisation</div><div class="value">{{ org }}</div></div>
    <div class="card"><div class="label">Contact</div><div class="value">{{ contact }}</div></div>
    <div class="card"><div class="label">Ville</div><div class="value">{{ city }}</div></div>
    <div class="card"><div class="label">E-mail</div><div class="value">{{ email }}</div></div>
  </div>

  <h2>Contexte identifie</h2>
  <p>{{ notes }}</p>

  <h2>Objectif du pilote</h2>
  <p>Centraliser les demandes, qualifier les situations, suivre les actions, securiser les acces et piloter les indicateurs cles.</p>

  <h2>Perimetre inclus</h2>
  <ul>
    <li>Entree structuree des demandes et qualification initiale.</li>
    <li>Suivi operationnel des situations, statuts et priorites.</li>
    <li>Tableau de bord de pilotage pour les equipes habilitees.</li>
    <li>Tracabilite des actions sensibles et connexions administratives.</li>
    <li>Accompagnement au cadrage et la prise en main.</li>
  </ul>

  <h2>Conditions proposees</h2>
  <div class="grid">
    <div class="card"><div class="label">DurEURe pilote</div><div class="value">60 jours</div></div>
    <div class="card"><div class="label">Tarif mensuel pilote</div><div class="price">{{ value }} EUR</div></div>
    <div class="card"><div class="label">Frais de mise en route</div><div class="value">Offerts pendant la phase pilote</div></div>
    <div class="card"><div class="label">etape actuelle</div><div class="value">{{ status }}</div></div>
  </div>

  <div class="cta">
    <h2>Prochaine etape proposee</h2>
    <p>Valider le perimetre du pilote, identifier un referent operationnel et planifier une reunion de lancement de 30 minutes.</p>
  </div>
</div>

<div class="actions">
  <a href="/admin/revenue">Retour Revenue</a>
  <button type="button" data-proposal-print class="primary">Imprimer / Enregistrer PDF</button>
</div>
<script defer src="/static/js/proposal-print.js"></script>
</body>
</html>
""",
            org=org,
            contact=contact,
            email=email,
            city=city,
            status=status,
            notes=notes,
            value=value,
            today=datetime.now().strftime("%d/%m/%Y"),
        )

    # --- End Proposal Engine Clean V2 ---

    @app.context_processor
    def inject_adaptive_experience():
        """Expose adaptive UI modules without replacing authorization."""
        modules = ()
        is_global_admin = False
        organization_type = ""
        dashboard_profile = resolve_dashboard_profile(None)

        try:
            actor = resolve_current_admin_actor()
            if actor.is_authenticated:
                is_global_admin = actor.has_founder_global_access
                structure = None
                structure_id = actor.structure_id

                if structure_id is not None:
                    structure = db.session.get(
                        Structure,
                        int(structure_id),
                    )

                modules = adaptive_modules(
                    structure,
                    global_admin=is_global_admin,
                )
                organization_type = (
                    (getattr(structure, "organization_type", None) or "")
                    .strip()
                    .lower()
                )
                dashboard_profile = resolve_dashboard_profile(structure)
        except Exception:
            app.logger.exception(
                "Failed to build adaptive experience for current admin user"
            )
            modules = ()

        return {
            "adaptive_modules": modules,
            "adaptive_module_enabled": (lambda module: module in modules),
            "adaptive_global_admin": is_global_admin,
            "ecole_sales_director_enabled": os.environ.get("HC_ECOLE_CUSTOMER_REVIEW")
            == "true",
            "adaptive_organization_type": organization_type,
            "adaptive_dashboard_profile": dashboard_profile,
        }

    return app


def _log_l10n_missing_once(
    *,
    locale: str,
    key: str,
    domain: str | None = None,
    fallback: str | None = None,
) -> None:
    cache_key = f"{(locale or '').lower()}:{(key or '').strip()}"
    if not cache_key or cache_key.endswith(":"):
        return
    with _L10N_MISSING_LOCK:
        if cache_key in _L10N_MISSING_SEEN:
            return
        if len(_L10N_MISSING_SEEN) > 10000:
            _L10N_MISSING_SEEN.clear()
        _L10N_MISSING_SEEN.add(cache_key)
    try:
        from flask import current_app

        current_app.logger.warning(
            "[L10N_MISSING] locale=%s key=%s domain=%s fallback=%s",
            locale,
            key,
            (domain or "-"),
            (fallback or ""),
        )
    except Exception:
        return


if __name__ == "__main__":
    app = create_app()
    app.run(debug=False, host="127.0.0.1")
