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

const liveTimeButton = document.getElementById("toggle-live-time");
const liveTimeSection = document.getElementById("live-time");

liveTimeSection.hidden = true;
liveTimeButton.hidden = false;
liveTimeButton.textContent = "Show real time";
liveTimeButton.setAttribute("aria-expanded", "false");
liveTimeButton.addEventListener("click", () => {
  const show = liveTimeSection.hidden;
  liveTimeSection.hidden = !show;
  liveTimeButton.textContent = show ? "Hide real time" : "Show real time";
  liveTimeButton.setAttribute("aria-expanded", String(show));
  if (show) updateLiveClocks();
});
