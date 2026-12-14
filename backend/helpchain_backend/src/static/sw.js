/* HelpChain Service Worker - minimal */
self.addEventListener("install", (event) => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

// Network-first: don't break the site if cache is empty
self.addEventListener("fetch", (event) => {
  // Private school requests must use the browser network stack directly.
  // Never apply offline cache fallback to authenticated school content.
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (/^\/(teachers|parents|admin\/parent-communications)(\/|$)/.test(url.pathname)) return;
  event.respondWith(
    fetch(event.request).catch(() =>
      caches.match(event.request).then((cached) =>
        cached || new Response("", { status: 503, statusText: "Offline" })
      )
    )
  );
});
