// Runs the browser's own passkey prompt and passes the result to the server, which does all the checking.
const form = document.querySelector("form[data-passkey]");
const note = document.querySelector("#note");

async function post(path, body) {
  const reply = await fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(data.error || "Something went wrong. Please try again.");
  return data;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  note.textContent = "";
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const setup = form.dataset.passkey === "setup";
    const options = await post(setup ? "/setup/begin" : "/signin/begin", setup ? { code: form.code.value } : {});
    const credential = setup
      ? await navigator.credentials.create({ publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options) })
      : await navigator.credentials.get({ publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(options) });
    const done = await post(setup ? "/setup/finish" : "/signin/finish", credential.toJSON());
    if (done.recovery && done.recovery.length) {
      document.querySelector("#codes").textContent = done.recovery.join("\n");
      document.querySelector("#recovery").hidden = false;
      form.hidden = true;
    } else {
      location.href = "/check";
    }
  } catch (error) {
    note.textContent = error.name === "NotAllowedError" ? "Cancelled or timed out. Please try again."
      : error.name === "InvalidStateError" ? "This device is already set up. Sign in instead." : error.message;
  } finally {
    button.disabled = false;
  }
});
