// FIDO2 / WebAuthn – Sicherheitsschlüssel (z. B. YubiKey) registrieren und verwenden.
(function () {
  "use strict";

  function b64uToBuf(s) {
    s = s.replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) { s += "="; }
    var bin = atob(s), a = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) { a[i] = bin.charCodeAt(i); }
    return a.buffer;
  }
  function bufToB64u(b) {
    if (!b) { return null; }
    var a = new Uint8Array(b), s = "";
    for (var i = 0; i < a.length; i++) { s += String.fromCharCode(a[i]); }
    return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function post(url, csrf, body) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify(body || {})
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) { throw new Error(data.error || ("Fehler " + r.status)); }
        return data;
      });
    });
  }
  function status(el, msg, isError) {
    if (!el) { return; }
    el.textContent = msg;
    el.className = "alert " + (isError ? "alert-error" : "alert-ok");
  }
  function friendly(err) {
    if (err && err.name === "NotAllowedError") { return "Abgebrochen oder Zeit abgelaufen. Bitte erneut versuchen."; }
    if (err && err.name === "InvalidStateError") { return "Dieser Schlüssel ist bereits registriert."; }
    if (err && err.name === "SecurityError") { return "Sicherheitsfehler: Seite muss über HTTPS mit dem richtigen Servernamen geöffnet sein."; }
    return (err && err.message) || "Unbekannter Fehler";
  }
  function supported() { return !!(window.PublicKeyCredential && navigator.credentials); }

  // ---------- Registrierung ----------
  var regBtn = document.getElementById("fido-register");
  if (regBtn) {
    regBtn.addEventListener("click", function () {
      var st = document.getElementById("fido-status");
      if (!supported()) { status(st, "Dieser Browser unterstützt keine Sicherheitsschlüssel.", true); return; }
      var csrf = regBtn.dataset.csrf;
      var name = (document.getElementById("fido-name") || {}).value || "";
      regBtn.disabled = true;
      status(st, "Bitte jetzt den Sicherheitsschlüssel einstecken und berühren …", false);
      post(regBtn.dataset.optionsUrl, csrf).then(function (o) {
        o.challenge = b64uToBuf(o.challenge);
        o.user.id = b64uToBuf(o.user.id);
        (o.excludeCredentials || []).forEach(function (c) { c.id = b64uToBuf(c.id); });
        return navigator.credentials.create({ publicKey: o });
      }).then(function (cred) {
        var r = cred.response;
        return post(regBtn.dataset.submitUrl, csrf, {
          name: name,
          credential: {
            id: cred.id, rawId: bufToB64u(cred.rawId), type: cred.type,
            authenticatorAttachment: cred.authenticatorAttachment || null,
            clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {},
            response: {
              clientDataJSON: bufToB64u(r.clientDataJSON),
              attestationObject: bufToB64u(r.attestationObject),
              transports: r.getTransports ? r.getTransports() : []
            }
          }
        });
      }).then(function (data) {
        window.location.href = data.redirect || "/sicherheit";
      }).catch(function (err) {
        status(st, friendly(err), true);
        regBtn.disabled = false;
      });
    });
  }

  // ---------- Anmeldung (2. Faktor) ----------
  var authBtn = document.getElementById("fido-login");
  function doLogin() {
    var st = document.getElementById("fido-status");
    if (!supported()) { status(st, "Dieser Browser unterstützt keine Sicherheitsschlüssel.", true); return; }
    var csrf = authBtn.dataset.csrf;
    authBtn.disabled = true;
    status(st, "Bitte Sicherheitsschlüssel einstecken und berühren …", false);
    post(authBtn.dataset.optionsUrl, csrf).then(function (o) {
      o.challenge = b64uToBuf(o.challenge);
      (o.allowCredentials || []).forEach(function (c) { c.id = b64uToBuf(c.id); });
      return navigator.credentials.get({ publicKey: o });
    }).then(function (cred) {
      var r = cred.response;
      return post(authBtn.dataset.submitUrl, csrf, {
        id: cred.id, rawId: bufToB64u(cred.rawId), type: cred.type,
        authenticatorAttachment: cred.authenticatorAttachment || null,
        clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {},
        response: {
          clientDataJSON: bufToB64u(r.clientDataJSON),
          authenticatorData: bufToB64u(r.authenticatorData),
          signature: bufToB64u(r.signature),
          userHandle: bufToB64u(r.userHandle)
        }
      });
    }).then(function (data) {
      window.location.href = data.redirect || "/";
    }).catch(function (err) {
      status(st, friendly(err), true);
      authBtn.disabled = false;
    });
  }
  if (authBtn) {
    authBtn.addEventListener("click", doLogin);
    if (authBtn.dataset.autostart === "1") { doLogin(); }
  }
})();
