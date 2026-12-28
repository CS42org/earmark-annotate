// Runs before the first paint, so the page opens in the last theme used.
try { document.documentElement.dataset.theme = JSON.parse(localStorage.getItem("apm-last")).theme; } catch (e) { /* first visit */ }
