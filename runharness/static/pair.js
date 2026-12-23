document.getElementById("pair").addEventListener("submit", async e => {
  e.preventDefault();
  const r = await fetch("/pair", {method: "POST", headers: {"content-type": "application/json", "x-runharness": "1"}, body: JSON.stringify({code: document.getElementById("code").value})});
  if (r.ok) location.href = "/"; else document.getElementById("msg").textContent = (await r.json()).error;
});
