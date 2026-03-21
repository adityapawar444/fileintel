const form = document.getElementById("scan-form");
const pathInput = document.getElementById("scan-path");
const result = document.getElementById("result");
const button = document.getElementById("scan-button");

function setResult(payload) {
  result.textContent = JSON.stringify(payload, null, 2);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  button.disabled = true;

  try {
    const response = await fetch("/scan", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ path: pathInput.value.trim() }),
    });

    const payload = await response.json();
    if (!response.ok) {
      setResult({ error: payload });
      return;
    }
    setResult(payload);
  } catch (error) {
    setResult({
      error: "Request failed",
      detail: String(error),
    });
  } finally {
    button.disabled = false;
  }
});
