/* Simple user profile (no login, no password, no server).
 * Asks name, age and city on first visit and keeps them only on this device
 * (localStorage). Used by the web app (templates/index.html) and inlined into the
 * Android page by gen_apk.py.
 *
 * Page hooks:  <span data-profile-slot></span>  -> "Hi, Name" button in the header
 *              <div data-age-note></div>        -> age-specific safety note in results
 *              AltMedProfile.decorate(el)       -> fill age notes after rendering results
 */
(function () {
  "use strict";
  var KEY = "altmed_profile";

  var CSS =
    ".pf-chip{position:absolute;top:12px;left:12px;background:rgba(255,255,255,.15);border:1px solid rgba(255,255,255,.25);color:#fff;padding:5px 10px;border-radius:8px;cursor:pointer;font-size:12px;max-width:40%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}" +
    ".pf-ov{position:fixed;inset:0;background:rgba(15,23,42,.55);display:flex;align-items:center;justify-content:center;z-index:1000;padding:16px}" +
    ".pf-box{background:#fff;color:#1a202c;width:100%;max-width:400px;border-radius:14px;box-shadow:0 10px 30px rgba(0,0,0,.3);padding:22px;font-family:inherit;max-height:100%;overflow-y:auto}" +
    ".pf-box h2{font-size:20px;margin:0 0 4px;color:#2b6cb0}.pf-box .pf-sub{font-size:13px;color:#718096;margin-bottom:14px}" +
    ".pf-box label{display:block;font-size:13px;font-weight:600;margin:10px 0 4px;color:#2d3748}" +
    ".pf-box label span{font-weight:400;color:#a0aec0}" +
    ".pf-box input{width:100%;padding:11px 12px;font-size:16px;border:2px solid #e2e8f0;border-radius:8px;outline:none;background:#fff;color:#1a202c;box-sizing:border-box}" +
    ".pf-box input:focus{border-color:#2b6cb0}.pf-box input.bad{border-color:#e53e3e}" +
    ".pf-select{width:100%;padding:11px 12px;font-size:16px;border:2px solid #e2e8f0;border-radius:8px;background:#fff;color:#1a202c;box-sizing:border-box}" +
    ".dark .pf-select{background:#1a202c;color:#e2e8f0;border-color:#4a5568}.pf-select.bad{border-color:#e53e3e}" +
    ".pf-err{color:#e53e3e;font-size:12px;min-height:16px;margin-top:3px}" +
    ".pf-hint{color:#718096;font-size:12px;margin-top:4px}.dark .pf-hint{color:#a0aec0}" +
    ".pf-btns{display:flex;gap:8px;margin-top:16px;flex-wrap:wrap}" +
    ".pf-btns button{flex:1;padding:12px;font-size:15px;border:none;border-radius:8px;cursor:pointer;font-weight:600}" +
    ".pf-save{background:#2b6cb0;color:#fff}.pf-skip{background:#edf2f7;color:#4a5568}" +
    ".pf-del{background:none;color:#e53e3e;font-size:12px;border:none;cursor:pointer;margin-top:12px;padding:0;text-decoration:underline}" +
    ".pf-priv{font-size:11px;color:#a0aec0;margin-top:12px;text-align:center}" +
    ".dark .pf-box{background:#2d3748;color:#e2e8f0}.dark .pf-box label{color:#e2e8f0}" +
    ".dark .pf-box input{background:#1a202c;color:#e2e8f0;border-color:#4a5568}.dark .pf-skip{background:#4a5568;color:#e2e8f0}" +
    ".pf-age{margin:0;padding:10px 16px;font-size:13px;background:#fffbeb;color:#975a16;border-top:1px solid #fefcbf}" +
    ".pf-age:empty{display:none}.dark .pf-age{background:#744210;color:#fefcbf;border-color:#744210}";

  function load() {
    var p;
    try { p = JSON.parse(localStorage.getItem(KEY)) || null; } catch (e) { return null; }
    if (p && typeof p === "object" && "phone" in p) {   // an older version also asked for a phone number: not kept any more
      delete p.phone;
      try { localStorage.setItem(KEY, JSON.stringify(p)); } catch (e) { /* storage blocked */ }
    }
    return p;
  }
  function save(p) {
    try { localStorage.setItem(KEY, JSON.stringify(p)); } catch (e) { /* storage blocked: keep for this visit */ }
    current = p;
  }
  var current = load();

  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    for (var k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (text != null) e.textContent = text;
    return e;
  }

  function validate(v) {
    var err = {};
    if (!/^[\p{L} .'-]{2,50}$/u.test(v.name)) err.name = "Please enter your name (2-50 letters).";
    var age = Number(v.age);
    if (!/^\d{1,3}$/.test(v.age) || age < 1 || age > 120) err.age = "Please enter an age between 1 and 120.";
    if (v.city.length > 40) err.city = "City name is too long.";
    return err;
  }

  function openForm(firstTime) {
    if (document.querySelector(".pf-ov")) return;
    var p = current || {};
    var ov = el("div", { "class": "pf-ov", role: "dialog", "aria-modal": "true" });
    var box = el("div", { "class": "pf-box" });
    box.appendChild(el("h2", null, firstTime ? "Welcome!" : "Your details"));
    box.appendChild(el("div", { "class": "pf-sub" },
      firstTime ? "Tell us a little about you before you start." : "Update your details below."));
    var form = el("form", { novalidate: "" });
    var countries = window.ALTMED_COUNTRIES || [];
    var fields = [
      ["name", "Your name", "", "text", "e.g. Sara Ahmed", "name"],
      ["age", "Your age", "", "number", "e.g. 30", "off"],
      ["city", "City", " (optional)", "text", "e.g. Karachi, Delhi, Toronto", "address-level2"]
    ];
    var inputs = {}, errs = {};
    fields.forEach(function (f) {
      var lab = el("label", { "for": "pf-" + f[0] }, f[1]);
      if (f[2]) lab.appendChild(el("span", null, f[2]));
      var inp = el("input", { id: "pf-" + f[0], type: f[3], placeholder: f[4], autocomplete: f[5],
                              maxlength: f[0] === "age" ? "3" : "50" });
      if (f[0] === "age") { inp.setAttribute("min", "1"); inp.setAttribute("max", "120"); inp.setAttribute("inputmode", "numeric"); }
      inp.value = p[f[0]] != null ? p[f[0]] : "";
      var er = el("div", { "class": "pf-err" });
      form.appendChild(lab); form.appendChild(inp); form.appendChild(er);
      inputs[f[0]] = inp; errs[f[0]] = er;
    });
    var countrySel = null;
    if (countries.length) {
      var cl = el("label", { "for": "pf-country" }, "Your country");
      cl.appendChild(el("span", null, " (you can change it any time)"));
      form.appendChild(cl);
      countrySel = el("select", { id: "pf-country", "class": "pf-select" });
      var currentCc = p.country || window.ALTMED_CURRENT_COUNTRY || "";
      var ph = el("option", { value: "", disabled: "" }, "Select your country");
      if (!currentCc) ph.selected = true;
      countrySel.appendChild(ph);
      countries.forEach(function (c) {
        var o = el("option", { value: c[0] }, c[1]);
        if (c[0] === currentCc) o.selected = true;
        countrySel.appendChild(o);
      });
      form.appendChild(countrySel);
      var countryErr = el("div", { "class": "pf-err" });
      form.appendChild(countryErr);
      form.appendChild(el("div", { "class": "pf-hint" },
        "Country not listed? Pick the closest one - generic (active ingredient) names are the same worldwide."));
    }
    var btns = el("div", { "class": "pf-btns" });
    btns.appendChild(el("button", { type: "submit", "class": "pf-save" }, firstTime ? "Continue" : "Save"));
    if (!firstTime) {
      var cancel = el("button", { type: "button", "class": "pf-skip" }, "Cancel");
      cancel.onclick = close;
      btns.appendChild(cancel);
    }
    form.appendChild(btns);
    if (!firstTime && current) {
      var del = el("button", { type: "button", "class": "pf-del" }, "Remove my details from this device");
      del.onclick = function () {
        try { localStorage.removeItem(KEY); } catch (e) { /* ignore */ }
        current = null; close(); refresh(); openForm(true);
      };
      form.appendChild(del);
    }
    form.appendChild(el("div", { "class": "pf-priv" },
      "Your details are saved only on this device (not encrypted) and never leave it. No account, no password."));

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var v = {};
      for (var k in inputs) v[k] = inputs[k].value.trim().replace(/\s+/g, " ");
      var bad = validate(v), first = null;
      for (k in inputs) {
        errs[k].textContent = bad[k] || "";
        inputs[k].classList.toggle("bad", !!bad[k]);
        if (bad[k] && !first) first = inputs[k];
      }
      if (countrySel) {
        var noCountry = !countrySel.value;
        countryErr.textContent = noCountry ? "Please select your country." : "";
        countrySel.classList.toggle("bad", noCountry);
        if (noCountry && !first) first = countrySel;
      }
      if (first) { first.focus(); return; }
      var before = current && current.country;
      save({ name: v.name, age: Number(v.age), city: v.city,
             country: countrySel ? countrySel.value : (before || ""), saved: new Date().toISOString() });
      close(); refresh();
      announce();
    });

    function close() { if (ov.parentNode) ov.parentNode.removeChild(ov); }
    box.appendChild(form);
    ov.appendChild(box);
    document.body.appendChild(ov);
    setTimeout(function () { inputs.name.focus(); }, 50);
  }

  function announce() {
    var ev;
    try { ev = new CustomEvent("altmed-profile", { detail: current }); }
    catch (e) { ev = document.createEvent("CustomEvent"); ev.initCustomEvent("altmed-profile", false, false, current); }
    document.dispatchEvent(ev);
  }

  function setCountry(cc) {
    if (current && cc && current.country !== cc) save(Object.assign({}, current, { country: cc }));
  }

  function ageNote(age) {
    if (!age) return "";
    if (age < 12) return "For a child (age " + age + "): doses and forms differ for children. Ask a doctor or pharmacist before switching brands.";
    if (age >= 65) return "Age " + age + ": older adults can be more sensitive to side effects. Check with your doctor before switching brands.";
    return "";
  }

  function decorate(root) {
    var note = ageNote(current && current.age);
    (root || document).querySelectorAll("[data-age-note]").forEach(function (n) {
      n.className = "pf-age";
      n.textContent = note;
    });
    // Label text for the user's age group (children under 12, older adults 65+) is shown only for a matching age.
    var age = current && current.age, group = !age ? "" : age < 12 ? "child" : age >= 65 ? "older" : "";
    (root || document).querySelectorAll("[data-age-info]").forEach(function (n) {
      n.hidden = n.getAttribute("data-age-info") !== group;
    });
  }

  function refresh() {
    document.querySelectorAll("[data-profile-slot]").forEach(function (slot) {
      slot.innerHTML = "";
      var chip = el("button", { type: "button", "class": "pf-chip", title: "Edit your details" },
                    current ? "Hi, " + current.name.split(" ")[0] : "Your details");
      chip.onclick = function () { openForm(!current); };
      slot.appendChild(chip);
    });
    decorate(document);
  }

  function init() {
    var st = el("style", null, CSS);
    document.head.appendChild(st);
    refresh();
    if (!current) openForm(true);
  }

  window.AltMedProfile = { get: function () { return current; }, open: function () { openForm(!current); },
                           decorate: decorate, setCountry: setCountry };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
