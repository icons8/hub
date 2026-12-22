// The "show" eye inside a secret's field (js/secrets.js): a hidden or code field (type=password) can be looked at while
// it is typed. Only what was typed is there — a saved value never comes to the page — so the eye shows nothing else.
import { el, icon } from "./dom.js";
import { t } from "./i18n.js";

// the field in a box of its own; a password-type field gets the eye at its end. `r.reveal` is the row's state: it stays
// when the window's fields are redrawn ("…" opened), and is gone with the window
export function inputBox(r, input) {
  const wrap = el("div", "sec-f-box");
  wrap.append(input);
  if (input.type !== "password" || input.disabled) return wrap;
  wrap.classList.add("pw");
  const eye = el("button", "btn quiet sec-f-eye");
  eye.type = "button";
  // both drawings stay in the button and the attribute picks one (css): a drawing put in at a press is bare for the frame
  // before Clean turns it into a mask
  eye.append(icon("visible"), icon("invisible"));
  const draw = () => {
    const shown = !!r.reveal;
    input.type = shown ? "text" : "password";
    eye.toggleAttribute("data-shown", shown);
    eye.setAttribute("aria-label", shown ? t("web.secrets.hide_password") : t("web.secrets.show_password"));
  };
  eye.addEventListener("click", () => { r.reveal = !r.reveal; draw(); });
  draw();
  wrap.append(eye);
  return wrap;
}
