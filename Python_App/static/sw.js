// Network-first service worker: always shows fresh results, falls back to the cache when the server cannot be reached.
// Searching without the server works only through /offline/ (the page whose search runs in the browser) after it and
// the chosen country's data (/offline/data/<CC>.json) have been stored once; the normal page needs the server.
const CACHE = "altmed-v4";
const PRECACHE_URLS = ["/", "/static/icon_192.png", "/static/icon_512.png", "/static/manifest.json"];
const OFFLINE_PAGE = "/offline/";

self.addEventListener("install", (e) => {
  e.waitUntil(
    caches.open(CACHE).then((cache) =>
      cache.addAll(PRECACHE_URLS).then(() => cache.add(OFFLINE_PAGE).catch(() => {}))   // the offline page may not exist
    )
  );
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
  );
  self.clients.claim();
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin) return;
  // search result pages (with a query string) are not stored; /offline/data/*.json and /static/* are
  const store = !url.search && (url.pathname === "/" || url.pathname === OFFLINE_PAGE ||
    url.pathname.startsWith("/offline/data/") || url.pathname.startsWith("/static/"));
  e.respondWith(
    fetch(e.request)
      .then((resp) => {
        if (resp.ok && store) {
          const copy = resp.clone();
          caches.open(CACHE).then((cache) => cache.put(e.request, copy));
        }
        return resp;
      })
      .catch(() =>
        (e.request.mode === "navigate" ? caches.match(OFFLINE_PAGE) : Promise.resolve(undefined))
          .then((page) => page || caches.match(e.request))
          .then((hit) => hit || caches.match("/"))
      )
  );
});
