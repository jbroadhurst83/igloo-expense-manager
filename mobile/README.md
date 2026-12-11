# Igloo Receipts (mobile)

A small Android and iOS app (React Native, Expo SDK 58) for Igloo staff:
take a photo of a receipt, and it is uploaded to the employee's own Dropbox.
Dropbox syncs it to their laptop, where **Igloo Expense Manager** picks it up
automatically and it's ready for "Read Receipts".

```
Phone: Take a Photo ──► Dropbox › Apps › Igloo Receipts ──(Dropbox sync)──► laptop
                                                          Igloo Expense Manager imports it
```

- Sign-in with the employee's own Dropbox account (OAuth 2 + PKCE, no secret). No company
  admin rights are needed anywhere: the Dropbox app is created by anyone in the Dropbox App Console.
- "App folder" access: the app can only see `Dropbox/Apps/Igloo Receipts`, nothing else in Dropbox.
- Photos are resized (long edge 2400 px) and saved as JPEG, roughly 0.5–1.5 MB each.
- Works offline: photos wait on the phone and upload in order once there's a connection.
- Tokens: refresh token in the iOS Keychain / Android Keystore (`expo-secure-store`),
  access token only in memory. Nothing is logged.
- Signing out revokes the session and deletes the phone's copies and list. Receipts are
  tied to the account that took them, so on a shared phone nobody's photos go to someone else.

Permissions asked: `account_info.read` (show who is signed in), `files.content.write`
(save photos into the app folder).

## 1. One-time: create the Dropbox app (5 minutes, no admin rights)

1. Go to the [Dropbox App Console](https://www.dropbox.com/developers/apps) and sign in
   with any Dropbox account (yours is fine) › **Create app**.
   - API: **Scoped access**. Access: **App folder**.
   - Name: `Igloo Receipts` (names are unique across Dropbox; if it's taken, pick another
     and set `EXPO_PUBLIC_DROPBOX_APP_NAME`, or keep the folder name below).
2. **Permissions** tab: tick `files.content.write` (and keep `account_info.read`) › **Submit**.
3. **Settings** tab:
   - **App folder name**: `Igloo Receipts` (this is the folder the laptop watches).
   - **OAuth 2 › Redirect URIs**: add `iglooreceipts://auth`.
   - **Allow public clients (Implicit Grant & PKCE)**: *Allow*.
   - **Development users**: click **Enable additional users** so colleagues can sign in
     (up to 500 users without applying for production).
   - Copy the **App key** (not the secret; the app never uses the secret).

## 2. Configure

```bash
cp .env.example .env.local      # then fill in the values (not committed)
```

| Variable | Meaning |
|---|---|
| `EXPO_PUBLIC_DROPBOX_APP_KEY` | App key from step 1 |
| `EXPO_PUBLIC_DROPBOX_APP_NAME` | App folder name, `Igloo Receipts` if unset |
| `IGLOO_BUNDLE_ID` | Android package / iOS bundle id, e.g. `com.yourcompany.receipts` |

## 3. Run on your phone (development)

The app uses native modules (secure storage, camera) and its own sign-in link
(`iglooreceipts://auth`), so use a **development build** rather than Expo Go:

```bash
npm install
npx eas-cli@latest login                 # free Expo account
npx eas-cli@latest build --profile development --platform android   # installable APK
npx expo start --dev-client              # then open the installed app
```

For iOS you need an Apple Developer account ($99/yr); register your iPhone with
`npx eas-cli@latest device:create`, then build with `--platform ios`.

Quick layout check in a browser (no camera, no secure storage): `npx expo start --web`.

## 4. Distribute to staff

- **Android:** `eas build --profile preview --platform android` gives an APK link to share,
  or publish to Google Play (internal testing track).
- **iOS:** TestFlight (`eas build -p ios` then `eas submit -p ios`), Apple Business Manager
  custom app.

## 5. On the laptop

Install the Dropbox desktop app and sign in with the same Dropbox account. Igloo Expense
Manager finds `Dropbox\Apps\Igloo Receipts` by itself once it exists (it appears after the
phone app's first upload); otherwise use **Tools › Phone receipts folder…**.
New photos are imported within about 30 seconds of Dropbox syncing them. Only the
top of the folder is watched, so receipts the app files into project and
"Submitted" subfolders are never imported twice, and receipts you remove from the
list stay removed.

## Code

| File | Role |
|---|---|
| `App.tsx` | Screens: sign-in, capture + upload list, account sheet |
| `src/auth.ts` | Dropbox sign-in (PKCE), token refresh, sign-out |
| `src/dropbox.ts` | Upload into the app folder (Dropbox API v2) |
| `src/queue.ts` | Photo processing and the persisted upload queue |
| `src/useReceipts.ts` | Upload loop: retries on reconnect and when the app reopens |
| `src/secureStorage.ts` | Chunked Keychain/Keystore storage |
| `app.config.ts` | App identity, permissions text, config from environment |

Checks: `npx tsc --noEmit`.
