// Replace the old offline document cache. Leave all player data and fighter caches alone.
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()));
self.addEventListener('activate',event=>event.waitUntil((async()=>{
  const scope=new URL(self.registration.scope);
  if(scope.pathname!=='/Battle-Of-Power/')return;
  await self.clients.claim();
  for(const key of await caches.keys()){
    if(key.startsWith('bop-shell:'+scope.pathname+':'))await caches.delete(key);
  }
  await self.registration.unregister();
})()));
