// The two dated answers and both sources are readable before enhancement.
(() => {
  const example = document.querySelector(".decision-example");
  const dates = example.querySelector("fieldset");
  const answers = example.querySelectorAll(".decision-answer p");

  function showDecision() {
    const selected = dates.querySelector("input:checked").value;
    for (const answer of answers) {
      answer.hidden = answer.id !== selected;
    }
  }

  dates.addEventListener("change", showDecision);
  window.addEventListener("pageshow", showDecision);
  showDecision();
  dates.hidden = false;
})();
