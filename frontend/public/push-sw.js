/* Web Push for the installed app (ADR F0018), loaded into the Workbox service
 * worker with importScripts. The server writes the words; this only shows
 * them and opens the page a tap asks for. A push must always show something:
 * the browser may turn push off for a site whose pushes show nothing. */

self.addEventListener('push', (event) => {
  let message = {}
  try {
    message = event.data ? event.data.json() : {}
  } catch {
    message = { body: event.data ? event.data.text() : '' }
  }
  // The instance's logo when the server sends one (ADR F0007), on this origin only.
  const icon = typeof message.icon === 'string' && message.icon.startsWith('/') && !message.icon.startsWith('//')
    ? message.icon
    : '/icon-192x192.png'
  const title = message.title || self.registration.scope.replace(/^https?:\/\//, '').replace(/\/$/, '')
  event.waitUntil(
    self.registration.showNotification(title, {
      body: message.body || '',
      tag: message.tag || undefined,
      icon,
      badge: '/favicon-96x96.png',
      data: { url: typeof message.url === 'string' && message.url.startsWith('/') ? message.url : '/notifications' },
    }),
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const target = new URL(event.notification.data?.url || '/notifications', self.location.origin).href
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((windows) => {
      for (const client of windows) {
        if (new URL(client.url).origin === self.location.origin && 'focus' in client) {
          return client.focus().then((focused) => (focused && 'navigate' in focused ? focused.navigate(target) : focused))
        }
      }
      return self.clients.openWindow(target)
    }),
  )
})
