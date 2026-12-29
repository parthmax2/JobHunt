const card = document.getElementById("card");
const said = card.querySelector(".said"), again = card.querySelector(".again"), acts = card.querySelectorAll("[data-say]");
const set = text => {
  said.textContent = text; said.hidden = again.hidden = !text;
  acts.forEach(b => b.disabled = !!text);
};
acts.forEach(b => b.onclick = () => { set(b.dataset.say); again.focus(); });
again.onclick = () => { set(""); acts[0].focus(); };

document.querySelectorAll(".copy").forEach(b => b.onclick = async () => {
  try {
    await navigator.clipboard.writeText(b.previousElementSibling.textContent);
    b.textContent = "Copied";
  } catch { b.textContent = "Select and copy"; }
  setTimeout(() => b.textContent = "Copy", 2000);
});
