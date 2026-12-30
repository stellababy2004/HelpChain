"""Render a consistent, offline, three-language set of public HelpChain illustrations.
All rows, counts and audit events below are explicitly fictional; never read the app/database.
Requires the development Playwright installation; does not use Pillow or network.
"""

import base64
import html
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

DATA = json.loads(
    r"""{"labels":{"tabs":[["Workspace","Работно пространство","Workspace"],["Demandes","Заявки","Requests"],["Partenaires","Партньори","Partners"],["Déploiement","Внедряване","Deployment"],["Pilotage","Управление","Management"],["Rapports","Отчети","Reports"],["Sécurité","Сигурност","Security"]],"badge":["Illustration · données fictives","Илюстрация · измислени данни","Illustration · fictional data"],"footer":["Exemple illustratif · aucune donnée réelle · interface non contractuelle","Илюстративен пример · без реални данни · интерфейс без договорно обвързване","Illustrative example · no real data · non-contractual interface"],"demo":["HelpChain · Démonstration","HelpChain · Демонстрация","HelpChain · Demonstration"],"excerpt":["Extrait de données fictives","Извадка от измислени данни","Extract of fictional data"]},"modules":{"workspace":{"title":["Centre de pilotage opérationnel","Център за оперативно управление","Operational management centre"],"subtitle":["Suivi des situations, attribution et coordination entre structures.","Проследяване, разпределяне и координация между организации.","Situation tracking, assignment and coordination between organisations."],"active":0,"cards":[[["Demandes ouvertes","Отворени заявки","Open requests"],"24",["Suivi en cours","Текущо проследяване","Ongoing tracking"]],[["À assigner","За разпределяне","To assign"],"5",["Affectation attendue","Очаква разпределяне","Assignment pending"]],[["Mises à jour aujourd’hui","Актуализирани днес","Updated today"],"12",["Activité du réseau","Дейност на мрежата","Network activity"]],[["À relancer","За напомняне","Follow up"],"3",["Suivi à reprendre","За последващи действия","Follow-up needed"]]],"panel":["Suivi des demandes","Проследяване на заявките","Request tracking"],"head":[["ID","ID","ID"],["Demande","Заявка","Request"],["Structure","Организация","Organisation"],["Priorité","Приоритет","Priority"],["Statut","Статус","Status"],["Responsable","Отговорник","Owner"],["Dernière activité","Последна дейност","Last activity"]],"rows":[[["DEMO-024","ДЕМО-024","DEMO-024"],["Accompagnement administratif","Административно съдействие","Administrative support"],["Structure A","Организация A","Organisation A"],{"v":["Haute","Висок","High"],"tone":"amber"},{"v":["En cours","В ход","In progress"],"tone":"blue"},["Équipe A","Екип A","Team A"],["Il y a 25 min","Преди 25 мин","25 min ago"]],[["DEMO-023","ДЕМО-023","DEMO-023"],["Coordination d’un rendez-vous","Координация на среща","Appointment coordination"],["Structure B","Организация B","Organisation B"],{"v":["Normale","Нормален","Normal"],"tone":"neutral"},{"v":["Assignée","Разпределена","Assigned"],"tone":"green"},["Équipe B","Екип B","Team B"],["Il y a 1 h","Преди 1 ч","1 h ago"]],[["DEMO-022","ДЕМО-022","DEMO-022"],["Appui à la mobilité","Съдействие за мобилност","Mobility support"],["Structure C","Организация C","Organisation C"],{"v":["Normale","Нормален","Normal"],"tone":"neutral"},{"v":["À qualifier","За уточняване","To qualify"],"tone":"amber"},["—","—","—"],["Il y a 2 h","Преди 2 ч","2 h ago"]],[["DEMO-021","ДЕМО-021","DEMO-021"],["Suivi d’une orientation","Проследяване на насочване","Referral follow-up"],["Structure A","Организация A","Organisation A"],{"v":["Haute","Висок","High"],"tone":"amber"},{"v":["À relancer","За напомняне","Follow up"],"tone":"amber"},["Équipe C","Екип C","Team C"],["Il y a 3 j","Преди 3 дни","3 days ago"]],[["DEMO-020","ДЕМО-020","DEMO-020"],["Demande d’information","Заявка за информация","Information request"],["Structure B","Организация B","Organisation B"],{"v":["Normale","Нормален","Normal"],"tone":"neutral"},{"v":["En cours","В ход","In progress"],"tone":"blue"},["Équipe B","Екип B","Team B"],["Hier","Вчера","Yesterday"]],[["DEMO-019","ДЕМО-019","DEMO-019"],["Vérification de suivi","Проверка на проследяването","Follow-up review"],["Structure C","Организация C","Organisation C"],{"v":["Normale","Нормален","Normal"],"tone":"neutral"},{"v":["Clôturée","Приключена","Closed"],"tone":"green"},["Équipe A","Екип A","Team A"],["Hier","Вчера","Yesterday"]]]},"partners":{"title":["Coordination entre organisations","Координация между организации","Coordination between organisations"],"subtitle":["Suivi partagé des orientations et des demandes autorisées.","Общо проследяване на насочвания и разрешени заявки.","Shared tracking of authorised referrals and requests."],"active":2,"cards":[[["Orientations partagées","Споделени насочвания","Shared referrals"],"4",["Périmètre autorisé","Разрешен обхват","Authorised scope"]],[["Confirmées","Потвърдени","Confirmed"],"2",["Validation fictive","Примерно потвърждение","Illustrative validation"]],[["En attente","В очакване","Pending"],"1",["Confirmation à obtenir","Очаква потвърждение","Confirmation pending"]],[["À relancer","За напомняне","Follow up"],"1",["Suivi partenaire","Проследяване от партньор","Partner follow-up"]]],"panel":["Orientations partenaires","Насочвания към партньори","Partner referrals"],"head":[["ID","ID","ID"],["Demande","Заявка","Request"],["Émetteur","Изпращач","Sender"],["Partenaire","Партньор","Partner"],["Validation","Потвърждение","Validation"],["Partage","Споделяне","Sharing"],["Prochaine action","Следващо действие","Next action"]],"rows":[[["DEMO-024","ДЕМО-024","DEMO-024"],["Accompagnement administratif","Административно съдействие","Administrative support"],["Structure A","Организация A","Organisation A"],["Structure B","Организация B","Organisation B"],{"v":["Confirmée","Потвърдена","Confirmed"],"tone":"green"},{"v":["Limité","Ограничено","Limited"],"tone":"blue"},["Planifier le suivi","Планиране на проследяване","Schedule follow-up"]],[["DEMO-023","ДЕМО-023","DEMO-023"],["Coordination d’un rendez-vous","Координация на среща","Appointment coordination"],["Structure B","Организация B","Organisation B"],["Structure C","Организация C","Organisation C"],{"v":["Confirmée","Потвърдена","Confirmed"],"tone":"green"},{"v":["Limité","Ограничено","Limited"],"tone":"blue"},["Confirmer la date","Потвърждаване на дата","Confirm the date"]],[["DEMO-022","ДЕМО-022","DEMO-022"],["Appui à la mobilité","Съдействие за мобилност","Mobility support"],["Structure C","Организация C","Organisation C"],["Structure A","Организация A","Organisation A"],{"v":["En attente","В очакване","Pending"],"tone":"amber"},{"v":["Non partagé","Несподелено","Not shared"],"tone":"neutral"},["Attendre la validation","Изчакване на потвърждение","Await validation"]],[["DEMO-021","ДЕМО-021","DEMO-021"],["Suivi d’une orientation","Проследяване на насочване","Referral follow-up"],["Structure A","Организация A","Organisation A"],["Structure C","Организация C","Organisation C"],{"v":["À relancer","За напомняне","Follow up"],"tone":"amber"},{"v":["Limité","Ограничено","Limited"],"tone":"blue"},["Relancer le partenaire","Напомняне към партньор","Follow up with partner"]]]},"deployment":{"title":["Préparation du déploiement","Подготовка за внедряване","Deployment preparation"],"subtitle":["Périmètre pilote, équipes et étapes de validation — scénario fictif.","Обхват на пилота, екипи и етапи на потвърждение — измислен сценарий.","Pilot scope, teams and validation steps — fictional scenario."],"active":3,"cards":[[["Structures pilotes","Пилотни организации","Pilot organisations"],"3",["Périmètre exemple","Примерен обхват","Example scope"]],[["Étapes définies","Определени етапи","Defined steps"],"6",["Plan de déploiement","План за внедряване","Deployment plan"]],[["Validées","Потвърдени","Validated"],"3",["Exemple de progression","Примерен напредък","Illustrative progress"]],[["À valider","За потвърждение","To validate"],"3",["Avant démarrage","Преди стартиране","Before launch"]]],"panel":["Plan de mise en place","План за внедряване","Implementation plan"],"head":[["ID","ID","ID"],["Étape","Етап","Step"],["Périmètre","Обхват","Scope"],["Responsable","Отговорник","Owner"],["Statut","Статус","Status"],["Prochaine action","Следващо действие","Next action"]],"rows":[[["CFG-01","CFG-01","CFG-01"],["Cadrer les usages","Определяне на използването","Define use cases"],["Structures A–C","Организации A–C","Organisations A–C"],["Équipe A","Екип A","Team A"],{"v":["Validée","Потвърден","Validated"],"tone":"green"},["Documenter le périmètre","Документиране на обхвата","Document scope"]],[["CFG-02","CFG-02","CFG-02"],["Définir les rôles","Определяне на ролите","Define roles"],["Périmètre pilote","Пилотен обхват","Pilot scope"],["Équipe B","Екип B","Team B"],{"v":["Validée","Потвърден","Validated"],"tone":"green"},["Revoir les autorisations","Преглед на правата","Review permissions"]],[["CFG-03","CFG-03","CFG-03"],["Configurer les équipes","Конфигуриране на екипите","Configure teams"],["Structures A–C","Организации A–C","Organisations A–C"],["Équipe C","Екип C","Team C"],{"v":["Validée","Потвърден","Validated"],"tone":"green"},["Vérifier la répartition","Проверка на разпределението","Review allocation"]],[["CFG-04","CFG-04","CFG-04"],["Tester avec données fictives","Тест с измислени данни","Test with fictional data"],["Périmètre pilote","Пилотен обхват","Pilot scope"],["Équipe A","Екип A","Team A"],{"v":["En cours","В ход","In progress"],"tone":"blue"},["Vérifier les scénarios","Проверка на сценариите","Verify scenarios"]],[["CFG-05","CFG-05","CFG-05"],["Revue sécurité et RGPD","Преглед на сигурност и ОРЗД","Security and GDPR review"],["Périmètre pilote","Пилотен обхват","Pilot scope"],["Équipe B","Екип B","Team B"],{"v":["À valider","За потвърждение","To validate"],"tone":"amber"},["Confirmer les contrôles","Потвърждаване на контролите","Confirm controls"]],[["CFG-06","CFG-06","CFG-06"],["Décision de démarrage","Решение за стартиране","Launch decision"],["Structures A–C","Организации A–C","Organisations A–C"],["Équipe A","Екип A","Team A"],{"v":["À valider","За потвърждение","To validate"],"tone":"amber"},["Revue du pilote","Преглед на пилота","Pilot review"]]]},"pilotage":{"title":["Pilotage & indicateurs","Управление и показатели","Management & indicators"],"subtitle":["Lecture opérationnelle des situations, priorités et délais convenus.","Оперативен преглед на ситуациите, приоритетите и договорените срокове.","Operational view of situations, priorities and agreed deadlines."],"active":4,"cards":[[["Demandes ouvertes","Отворени заявки","Open requests"],"24",["Suivi en cours","Текущо проследяване","Ongoing tracking"]],[["À assigner","За разпределяне","To assign"],"5",["Affectation attendue","Очаква разпределяне","Assignment pending"]],[["Mises à jour aujourd’hui","Актуализирани днес","Updated today"],"12",["Activité du réseau","Дейност на мрежата","Network activity"]],[["À relancer","За напомняне","Follow up"],"3",["Suivi à reprendre","За последващи действия","Follow-up needed"]]],"panel":["Situations à suivre","Ситуации за проследяване","Situations to track"],"head":[["ID","ID","ID"],["Demande","Заявка","Request"],["Structure","Организация","Organisation"],["Priorité","Приоритет","Priority"],["Statut","Статус","Status"],["Responsable","Отговорник","Owner"],["Dernière activité","Последна дейност","Last activity"]],"rows":[[["DEMO-024","ДЕМО-024","DEMO-024"],["Accompagnement administratif","Административно съдействие","Administrative support"],["Structure A","Организация A","Organisation A"],{"v":["Haute","Висок","High"],"tone":"amber"},{"v":["En cours","В ход","In progress"],"tone":"blue"},["Équipe A","Екип A","Team A"],["Il y a 25 min","Преди 25 мин","25 min ago"]],[["DEMO-023","ДЕМО-023","DEMO-023"],["Coordination d’un rendez-vous","Координация на среща","Appointment coordination"],["Structure B","Организация B","Organisation B"],{"v":["Normale","Нормален","Normal"],"tone":"neutral"},{"v":["Assignée","Разпределена","Assigned"],"tone":"green"},["Équipe B","Екип B","Team B"],["Il y a 1 h","Преди 1 ч","1 h ago"]],[["DEMO-022","ДЕМО-022","DEMO-022"],["Appui à la mobilité","Съдействие за мобилност","Mobility support"],["Structure C","Организация C","Organisation C"],{"v":["Normale","Нормален","Normal"],"tone":"neutral"},{"v":["À qualifier","За уточняване","To qualify"],"tone":"amber"},["—","—","—"],["Il y a 2 h","Преди 2 ч","2 h ago"]],[["DEMO-021","ДЕМО-021","DEMO-021"],["Suivi d’une orientation","Проследяване на насочване","Referral follow-up"],["Structure A","Организация A","Organisation A"],{"v":["Haute","Висок","High"],"tone":"amber"},{"v":["À relancer","За напомняне","Follow up"],"tone":"amber"},["Équipe C","Екип C","Team C"],["Il y a 3 j","Преди 3 дни","3 days ago"]],[["DEMO-020","ДЕМО-020","DEMO-020"],["Demande d’information","Заявка за информация","Information request"],["Structure B","Организация B","Organisation B"],{"v":["Normale","Нормален","Normal"],"tone":"neutral"},{"v":["En cours","В ход","In progress"],"tone":"blue"},["Équipe B","Екип B","Team B"],["Hier","Вчера","Yesterday"]],[["DEMO-019","ДЕМО-019","DEMO-019"],["Vérification de suivi","Проверка на проследяването","Follow-up review"],["Structure C","Организация C","Organisation C"],{"v":["Normale","Нормален","Normal"],"tone":"neutral"},{"v":["Clôturée","Приключена","Closed"],"tone":"green"},["Équipe A","Екип A","Team A"],["Hier","Вчера","Yesterday"]]]},"reporting":{"title":["Rapport opérationnel","Оперативен отчет","Operational report"],"subtitle":["Synthèse des indicateurs de coordination — période illustrative.","Обобщение на показателите за координация — примерен период.","Summary of coordination indicators — illustrative period."],"active":5,"cards":[[["Demandes ouvertes","Отворени заявки","Open requests"],"24",["Suivi en cours","Текущо проследяване","Ongoing tracking"]],[["À assigner","За разпределяне","To assign"],"5",["Affectation attendue","Очаква разпределяне","Assignment pending"]],[["Mises à jour aujourd’hui","Актуализирани днес","Updated today"],"12",["Activité du réseau","Дейност на мрежата","Network activity"]],[["À relancer","За напомняне","Follow up"],"3",["Suivi à reprendre","За последващи действия","Follow-up needed"]]],"panel":["Synthèse par structure","Обобщение по организации","Summary by organisation"],"head":[["Structure","Организация","Organisation"],["Demandes ouvertes","Отворени заявки","Open requests"],["À assigner","За разпределяне","To assign"],["Mises à jour","Актуализирани","Updated"],["À relancer","За напомняне","Follow up"],["Action proposée","Предложено действие","Suggested action"]],"rows":[[["Structure A","Организация A","Organisation A"],["10","10","10"],["2","2","2"],["5","5","5"],["1","1","1"],["Revoir les priorités","Преглед на приоритетите","Review priorities"]],[["Structure B","Организация B","Organisation B"],["8","8","8"],["2","2","2"],["4","4","4"],["1","1","1"],["Confirmer les affectations","Потвърждаване на разпределенията","Confirm assignments"]],[["Structure C","Организация C","Organisation C"],["6","6","6"],["1","1","1"],["3","3","3"],["1","1","1"],["Suivre les actions","Проследяване на действията","Track actions"]],[["Total","Общо","Total"],["24","24","24"],["5","5","5"],["12","12","12"],["3","3","3"],["Préparer la revue","Подготовка на прегледа","Prepare review"]]]},"security":{"title":["Sécurité & traçabilité","Сигурност и проследимост","Security & traceability"],"subtitle":["Exemples fictifs de contrôles d’accès et de journalisation.","Измислени примери за контрол на достъпа и одитни записи.","Fictional examples of access controls and audit logging."],"active":6,"cards":[[["Rôles illustrés","Примерни роли","Illustrated roles"],"3",["Droits par rôle","Права според ролята","Role-based permissions"]],[["Événements illustrés","Примерни събития","Illustrated events"],"6",["Journal d’exemple","Примерен дневник","Example audit log"]],[["Refus illustrés","Примерни откази","Illustrated denials"],"1",["Contrôle d’accès","Контрол на достъпа","Access control"]],[["Actions à revoir","Действия за преглед","Actions to review"],"1",["Revue de sécurité","Преглед на сигурността","Security review"]]],"panel":["Journal d’audit illustratif","Примерен одитен дневник","Illustrative audit log"],"head":[["ID","ID","ID"],["Événement","Събитие","Event"],["Acteur fictif","Измислен участник","Fictional actor"],["Périmètre","Обхват","Scope"],["Résultat","Резултат","Result"],["Dernière activité","Последна дейност","Last activity"]],"rows":[[["AUD-006","AUD-006","AUD-006"],["Connexion","Вход","Sign-in"],["Administrateur A","Администратор A","Administrator A"],["Structure A","Организация A","Organisation A"],{"v":["Autorisé","Разрешено","Allowed"],"tone":"green"},["Il y a 10 min","Преди 10 мин","10 min ago"]],[["AUD-005","AUD-005","AUD-005"],["Consultation de demande","Преглед на заявка","Request viewed"],["Opérateur B","Оператор B","Operator B"],["Structure B","Организация B","Organisation B"],{"v":["Autorisé","Разрешено","Allowed"],"tone":"green"},["Il y a 25 min","Преди 25 мин","25 min ago"]],[["AUD-004","AUD-004","AUD-004"],["Modification de statut","Промяна на статуса","Status changed"],["Opérateur A","Оператор A","Operator A"],["Structure A","Организация A","Organisation A"],{"v":["Autorisé","Разрешено","Allowed"],"tone":"green"},["Il y a 1 h","Преди 1 ч","1 h ago"]],[["AUD-003","AUD-003","AUD-003"],["Accès hors périmètre","Достъп извън обхвата","Out-of-scope access"],["Partenaire C","Партньор C","Partner C"],["Structure A","Организация A","Organisation A"],{"v":["Refusé","Отказано","Denied"],"tone":"red"},["Il y a 2 h","Преди 2 ч","2 h ago"]],[["AUD-002","AUD-002","AUD-002"],["Revue d’habilitation","Преглед на правата","Permission review"],["Administrateur A","Администратор A","Administrator A"],["Structure A","Организация A","Organisation A"],{"v":["À revoir","За преглед","Review"],"tone":"amber"},["Hier","Вчера","Yesterday"]],[["AUD-001","AUD-001","AUD-001"],["Fin de session","Край на сесията","Session ended"],["Opérateur B","Оператор B","Operator B"],["Structure B","Организация B","Organisation B"],{"v":["Enregistré","Записано","Recorded"],"tone":"blue"},["Hier","Вчера","Yesterday"]]]}}}"""
)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "static/img/product"
LANGS = ("fr", "bg", "en")
W, H = 1774, 887

CSS = """
*{box-sizing:border-box}body{margin:0;background:#f4f7fb;color:#142942;font:22px "Segoe UI",Arial,sans-serif}
header{height:74px;background:white;border-bottom:1px solid #d6e0ee;display:flex;align-items:center;padding:0 40px;gap:27px;color:#294361;font-size:19px;font-weight:600;white-space:nowrap}
header strong{font-size:30px;color:#101f3d;letter-spacing:-.7px}header .active{color:#174cda;border-bottom:4px solid #174cda;height:74px;display:flex;align-items:center}
.badge{margin-left:auto;background:#e8efff;color:#174cda;border-radius:20px;padding:8px 18px;font-size:18px}
main{padding:25px 38px}h1{font-size:36px;margin:0 0 5px}p{margin:0;color:#51667c;font-size:20px}
.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:18px;margin:20px 0}
.metric{border:1px solid #d4dfeb;background:white;border-radius:13px;padding:15px 20px;border-top:4px solid #2458d4;min-height:132px}
.metric:nth-child(2){border-top-color:#d3962c}.metric:nth-child(3){border-top-color:#14866a}.metric:nth-child(4){border-top-color:#9468bf}
.metric span{display:block;color:#546b83;font-size:18px;font-weight:650;line-height:1.2}.metric b{font-size:38px;display:block;margin:4px 0 1px}
.panel{border:1px solid #d4dfeb;background:white;border-radius:14px;overflow:hidden}
.panelhead{padding:14px 20px;border-bottom:1px solid #dbe5ed;display:flex;justify-content:space-between;align-items:center;font-weight:700;font-size:25px}
.panelhead small{font-size:18px;color:#526b84;font-weight:500}
table{width:100%;border-collapse:collapse;font-size:19px;table-layout:auto}
th{text-align:left;background:#edf3f9;padding:12px 14px;font-size:17px;color:#50657b;line-height:1.2}
td{padding:11px 14px;border-bottom:1px solid #e4ebf2;line-height:1.25;vertical-align:middle}
td:first-child{color:#486078;font-weight:650;white-space:nowrap}
td:nth-child(2){font-weight:600}tr:last-child td{border-bottom:0}
tbody tr{height:60px}.four tbody tr{height:90px}
.status{display:inline-block;font-size:17px;border-radius:18px;background:#edf2f8;padding:5px 10px;color:#304d64;font-weight:600;white-space:nowrap}
.status.blue{color:#2255b0;background:#e6eeff}.status.green{color:#137a5e;background:#e3f5ec}
.status.amber{color:#98620a;background:#fff0d6}.status.red{color:#ab2635;background:#fde8eb}
.foot{padding:15px 3px;color:#53657a;font-size:18px;display:flex;justify-content:space-between;gap:16px}
"""


def escape(text):
    return html.escape(str(text), quote=True)


def build(module, loc):
    i = LANGS.index(loc)
    g = DATA["labels"]
    m = DATA["modules"][module]

    def t(v):
        return escape(v[i])

    nav = "".join(
        f'<span class="{"active" if n == m["active"] else ""}">{t(tab)}</span>'
        for n, tab in enumerate(g["tabs"])
    )
    cards = "".join(
        f'<div class="metric"><span>{t(label)}</span><b>{escape(value)}</b><p>{t(detail)}</p></div>'
        for label, value, detail in m["cards"]
    )
    th = "".join(f"<th>{t(col)}</th>" for col in m["head"])

    def cell(col):
        if isinstance(col, dict):
            return f'<span class="status {escape(col["tone"])}">{t(col["v"])}</span>'
        return t(col)

    body = "".join(
        "<tr>" + "".join("<td>" + cell(c) + "</td>" for c in row) + "</tr>"
        for row in m["rows"]
    )
    design = "four" if len(m["rows"]) == 4 else ""
    return f'<!doctype html><html lang="{loc}"><meta charset="utf-8"><style>{CSS}</style><body><header><strong>HelpChain</strong>{nav}<span class="badge">{t(g["badge"])}</span></header><main><h1>{t(m["title"])}</h1><p>{t(m["subtitle"])}</p><div class="metrics">{cards}</div><div class="panel {design}"><div class="panelhead">{t(m["panel"])}<small>{t(g["excerpt"])}</small></div><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div><div class="foot"><span>{t(g["footer"])}</span><span>{t(g["demo"])}</span></div></main></body></html>'


def filename(module, loc):
    return f"helpchain-public-demo-{module}-{loc}.png"


def render():
    targets = [OUT / filename(m, locale) for m in DATA["modules"] for locale in LANGS]
    # Do not silently overwrite prior versions or other working changes.
    assert not any(
        p.exists() for p in targets
    ), "STOP: target exists; review before rerender"
    with TemporaryDirectory(prefix="hc-public-demo-") as tmp, sync_playwright() as pw:
        tmp = Path(tmp)
        try:
            browser = pw.chromium.launch(headless=True)
        except Exception:
            browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(
            viewport={"width": W, "height": H}, device_scale_factor=1
        )
        page.route("**/*", lambda route: route.abort())
        for module, data in DATA["modules"].items():
            for loc in LANGS:
                page.set_content(build(module, loc), wait_until="load")
                assert page.locator("tbody tr").count() == len(data["rows"])
                assert page.locator(".metric").count() == 4
                assert (
                    page.locator(".badge").inner_text()
                    == DATA["labels"]["badge"][LANGS.index(loc)]
                )
                assert page.evaluate(
                    "() => document.documentElement.scrollWidth <= innerWidth"
                )
                for selector in ("header", ".metrics", ".panel", ".foot"):
                    box = page.locator(selector).bounding_box()
                    assert (
                        box["x"] >= 0
                        and box["x"] + box["width"] <= W
                        and box["y"] + box["height"] <= H
                    ), (module, loc, selector, box)
                page.screenshot(
                    path=str(tmp / filename(module, loc)), animations="disabled"
                )
                print("PASS", module, loc, flush=True)
        # Contact sheet for visual acceptance, stored alongside temporary verification logs.
        sheet = '<html><meta charset="utf-8"><style>body{margin:12px;background:#dae3ee;font:18px Arial;color:#142942}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}img{width:100%;display:block}figure{margin:0;background:white}figcaption{padding:4px;text-align:center}</style><div class="grid">'
        for module in DATA["modules"]:
            for loc in LANGS:
                b64 = base64.b64encode(
                    (tmp / filename(module, loc)).read_bytes()
                ).decode("ascii")
                sheet += f'<figure><figcaption>{module} · {loc}</figcaption><img src="data:image/png;base64,{b64}"></figure>'
        sheet += "</div>"
        page.set_viewport_size({"width": 1500, "height": 1700})
        page.set_content(sheet, wait_until="load")
        page.screenshot(
            path=str(
                Path.home()
                / "AppData/Local/HelpChain-public-demo-contact-sheet-20261230.png"
            ),
            full_page=True,
        )
        browser.close()
        for target in targets:
            assert not target.exists()
            target.write_bytes((tmp / target.name).read_bytes())
        print(f"PASS: {len(targets)} local illustrations rendered at {W}x{H}")


if __name__ == "__main__":
    render()
