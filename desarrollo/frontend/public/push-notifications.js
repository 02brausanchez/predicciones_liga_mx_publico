self.addEventListener("push", (event) => {
  const message = event.data ? event.data.json() : {};
  event.waitUntil(
    self.registration.showNotification(message.title || "Resultado disponible", {
      body: message.body || "Consulta el historial de tus pronósticos.",
      data: { url: message.url || "/" },
      icon: message.icon || "/logos/notificaciones/resultado-del-partido.png",
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL(event.notification.data?.url || "/", self.location.origin);
  event.waitUntil(self.clients.openWindow(url.href));
});
