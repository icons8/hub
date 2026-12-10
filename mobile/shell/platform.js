// The system's look on <html> before the first paint (a classic script in <head>, not the module app.js, which runs
// after its imports): Android's background differs from iOS's, and the launch screen already shows the platform's own
// colour — painted first in the other one, the page would flash. The same rule as platformOf in screen.mjs.
(() => {
  const p = window.Capacitor?.getPlatform?.();
  const android = p === "android" || (p !== "ios" && /android/i.test(navigator.userAgent));
  document.documentElement.classList.add(android ? "android" : "ios");
})();
