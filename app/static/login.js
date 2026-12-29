const field = document.getElementById("password"), reveal = document.getElementById("reveal");
reveal.hidden = false;
reveal.onclick = () => {
  const show = field.type === "password";
  field.type = show ? "text" : "password";
  reveal.textContent = show ? "Hide" : "Show";
  field.focus();
};
