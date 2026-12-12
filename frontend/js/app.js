const statusText = document.querySelector("#status-text");
const dot = document.querySelector(".dot");

fetch("/api/health")
  .then((response) => {
    if (!response.ok) throw new Error("Backend unavailable");
    return response.json();
  })
  .then((data) => {
    statusText.textContent = `${data.app} działa poprawnie`;
    dot.classList.add("ok");
  })
  .catch(() => {
    statusText.textContent = "Nie można połączyć się z backendem";
  });
