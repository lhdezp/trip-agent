const ERROR_MESSAGES = {
  invalid: "La clave no es correcta. Volvé a intentar.",
  rate: "Demasiados intentos fallidos. Esperá unos minutos y volvé a probar.",
  session: "Tu sesión venció. Ingresá la clave de nuevo.",
};

const errorBox = document.querySelector("#login-error");
const secretInput = document.querySelector("#secret");
const toggleButton = document.querySelector("#toggle-secret");

const errorCode = new URLSearchParams(window.location.search).get("error");
if (errorCode && ERROR_MESSAGES[errorCode]) {
  errorBox.textContent = ERROR_MESSAGES[errorCode];
  errorBox.hidden = false;
}

if (toggleButton && secretInput) {
  toggleButton.addEventListener("click", () => {
    const showing = secretInput.type === "text";
    secretInput.type = showing ? "password" : "text";
    toggleButton.textContent = showing ? "Mostrar" : "Ocultar";
    toggleButton.setAttribute("aria-pressed", showing ? "false" : "true");
    secretInput.focus();
  });
}

if (secretInput) secretInput.focus();
