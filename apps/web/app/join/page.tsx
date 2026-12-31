"use client";
import { useEffect, useState } from "react";
import { t } from "../../lib/i18n";
import { NewAccountForm } from "../SignIn";

/** Opened from an invitation. The part after "#" never leaves the browser until the form is sent, and is taken out of the address at once. */
export default function Page() {
  const [token, setToken] = useState<string | null>(null), [done, setDone] = useState("");
  useEffect(() => { setToken(window.location.hash.slice(1)); history.replaceState(null, "", window.location.pathname); }, []);
  return <main className="ops-workspace"><section className="ops-panel ui-signin"><h1>{t("You are invited")}</h1>
    {done ? <><p role="status">{t("Your account {name} is ready.", { name: done })}</p><a className="ops-button" href="/">{t("Sign in")}</a></>
      : token ? <><p className="ops-copy">{t("Choose a username and a password. What you may see and do was set by the person who invited you.")}</p><NewAccountForm token={token} onDone={setDone} /></>
        : token === "" && <p className="ui-error">{t("Open the complete link of the invitation, including the part after the # sign.")}</p>}</section></main>;
}
