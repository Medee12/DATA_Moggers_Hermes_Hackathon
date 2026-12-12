// Display the real time in the signed-in person's time zone.
function updateLiveClocks() {
  const now = new Date();
  document.querySelectorAll(".live-clock").forEach((clock) => {
    clock.textContent = new Intl.DateTimeFormat("en-GB", {
      timeZone: clock.dataset.timezone,
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23"
    }).format(now);
  });
}

updateLiveClocks();
setInterval(updateLiveClocks, 1000);
