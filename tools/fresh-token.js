// Mint a fresh access token from the stored refresh token.
//
// The JuiceMind bearer tokens are Firebase ID tokens and they expire after an
// hour; the refresh token in .work/live-token.json is good for weeks.  So
// when a tool starts failing with 403 FORBIDDEN, run this first.
//
// The API key below is the public Firebase web API key -- it is in the page
// source of play.juicemind.com and identifies the project, it does not
// authenticate a user on its own.

const fs = require('fs');
const path = require('path');

const LIVE = path.join(__dirname, '..', '.work', 'live-token.json');
const API_KEY = 'AIzaSyBQxN5hUH9HCpvmFZ7rmeYPMprdle_3GsQ';

async function main() {
  const live = JSON.parse(fs.readFileSync(LIVE, 'utf8'));
  const res = await fetch(
    'https://securetoken.googleapis.com/v1/token?key=' + API_KEY, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        grant_type: 'refresh_token',
        refresh_token: live.refreshToken,
      }),
    });
  if (!res.ok) {
    console.error('refresh failed:', res.status, await res.text());
    process.exit(1);
  }
  const fresh = await res.json();
  live.token = fresh.access_token;
  fs.writeFileSync(LIVE, JSON.stringify(live, null, 2));
  console.log('fresh token written to .work/live-token.json, valid for',
              fresh.expires_in, 'seconds');
}

main();
