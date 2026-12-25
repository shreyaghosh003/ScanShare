// No sensitive pages, files, tokens or API responses are cached.
self.addEventListener("install",()=>self.skipWaiting());
self.addEventListener("activate",e=>e.waitUntil(self.clients.claim()));
self.addEventListener("fetch",e=>{if(e.request.method==="GET"&&new URL(e.request.url).origin===location.origin&&new URL(e.request.url).pathname.startsWith("/static/"))e.respondWith(fetch(e.request));});
