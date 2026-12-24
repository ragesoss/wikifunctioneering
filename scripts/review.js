{
  const body = document.body, copy = document.getElementById("copy");
  if (innerWidth <= 760) for (const d of document.querySelectorAll("nav details")) d.open = false;
  copy?.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(copy.dataset.text); copy.textContent = "Copied"; }
    catch { copy.textContent = copy.dataset.text; }
    setTimeout(() => { copy.textContent = "Copy approval"; }, 4000);
  });
  setInterval(async () => {
    if (document.hidden) return;
    try {
      const r = await fetch("/code/" + encodeURIComponent(body.dataset.slug));
      if (r.ok && (await r.text()) !== body.dataset.code) {
        document.getElementById("stale").hidden = false;
        if (copy) copy.disabled = true;
      }
    } catch { /* the server was stopped; the page still reads */ }
  }, 4000);
}
