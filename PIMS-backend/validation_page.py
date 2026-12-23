import json
from secrets import token_urlsafe

from workers import Response


def validation_page(supabase_url, public_key):
    nonce = token_urlsafe(24)
    config = json.dumps({"url": supabase_url, "key": public_key}).replace("<", "\\u003c")
    html = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PHX backend read-only validation</title>
<main>
  <h1>PHX backend read-only validation</h1>
  <p>Sign in with your existing PHX account to check profile, inventory, kits, and dashboard access.</p>
  <form>
    <p><label>Email <input id="email" type="email" autocomplete="username" required></label></p>
    <p><label>Password <input id="password" type="password" autocomplete="current-password" required></label></p>
    <button>Run read-only checks</button>
  </form>
  <p id="status" role="status"></p>
  <ul id="results"></ul>
</main>
<script nonce="__NONCE__">
const config = __CONFIG__;
const form = document.querySelector('form');
const status = document.querySelector('#status');
const results = document.querySelector('#results');
const button = form.querySelector('button');
const password = document.querySelector('#password');
form.addEventListener('submit', async (event) => {
  event.preventDefault();
  button.disabled = true;
  results.replaceChildren();
  status.textContent = 'Checking sign-in and read access…';
  try {
    const response = await fetch(config.url + '/auth/v1/token?grant_type=password', {
      method: 'POST',
      headers: {apikey: config.key, 'Content-Type': 'application/json'},
      body: JSON.stringify({email: document.querySelector('#email').value, password: password.value}),
      signal: AbortSignal.timeout(25000)
    });
    password.value = '';
    if (!response.ok) throw Error('Sign-in failed (HTTP ' + response.status + ').');
    const {access_token} = await response.json();
    if (!access_token) throw Error('Sign-in returned no session.');
    const checks = [
      ['/api/auth/me', 'Profile', value => typeof value.person_id === 'string' && value.system_role],
      ['/api/assets', 'Inventory', value => Array.isArray(value) && value.length > 0],
      ['/api/kits', 'Kits', value => Array.isArray(value)],
      ['/api/requests/dashboard-summary', 'Dashboard', value => Number.isInteger(value.total)],
      ['/api/requests/equipment', 'Request equipment', value => Array.isArray(value) ||
        (value && Array.isArray(value.assets) && Array.isArray(value.kits))]
    ];
    const outcomes = await Promise.all(checks.map(async ([path, label, accepts]) => {
      try {
        const result = await fetch(path, {
          headers: {Authorization: 'Bearer ' + access_token},
          signal: AbortSignal.timeout(25000)
        });
        if (!result.ok) return [label, 'HTTP ' + result.status, false];
        const value = await result.json();
        if (!accepts(value)) return [label, 'unexpected response', false];
        return [label, 'passed' + (Array.isArray(value) ? ' (' + value.length + ')' : ''), true];
      } catch (error) {
        return [label, error.name, false];
      }
    }));
    for (const [label, outcome] of outcomes) {
      const row = document.createElement('li');
      row.textContent = label + ' — ' + outcome;
      results.append(row);
    }
    status.textContent = outcomes.every((outcome) => outcome[2])
      ? 'All authenticated read-only checks passed.' : 'One or more authenticated checks failed.';
  } catch (error) {
    status.textContent = error.message;
  } finally {
    password.value = '';
    button.disabled = false;
  }
});
</script>
"""
    return Response(
        html.replace("__NONCE__", nonce).replace("__CONFIG__", config),
        headers={
            "Content-Type": "text/html; charset=utf-8",
            "Cache-Control": "no-store",
            "Content-Security-Policy": (
                f"default-src 'none'; script-src 'nonce-{nonce}'; "
                f"connect-src 'self' {supabase_url}; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
            ),
        },
    )
