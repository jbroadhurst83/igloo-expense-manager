# Igloo Receipts (mobile)

A small Android and iOS app (React Native, Expo SDK 58) for Igloo staff:
take a photo of a receipt, and it is uploaded to the employee's own OneDrive.
OneDrive syncs it to their laptop, where **Igloo Expense Manager** picks it up
automatically and it's ready for "Read Receipts".

```
Phone: Take a Photo ──► OneDrive › Igloo Receipts ──(OneDrive sync)──► laptop
                                                    Igloo Expense Manager imports it
```

- Sign-in with the employee's Microsoft 365 account (authorization code + PKCE, no secret).
- Photos are resized (long edge 2400 px) and saved as JPEG, roughly 0.5–1.5 MB each.
- Works offline: photos wait on the phone and upload in order once there's a connection.
- Tokens: refresh token in the iOS Keychain / Android Keystore (`expo-secure-store`),
  access token only in memory. Nothing is logged.
- Signing out deletes the phone's copies and list, so a shared phone leaks nothing.
- Folder name is configurable per build and per user (tap your initials).

Permissions asked: Microsoft Graph `User.Read`, `Files.ReadWrite`, `offline_access`.
The app only ever writes into the chosen receipts folder.

## 1. One-time: Azure app registration (an Entra admin does this)

1. [Entra admin centre](https://entra.microsoft.com) › **App registrations** › **New registration**.
   - Name: `Igloo Receipts`
   - Supported account types: **Accounts in this organizational directory only**
   - Redirect URI: platform **Public client/native (mobile & desktop)**, value `iglooreceipts://auth`
2. On the app's **Overview**, copy the **Application (client) ID** and **Directory (tenant) ID**.
3. **Authentication** › Advanced settings › **Allow public client flows**: *Yes*.
4. **API permissions** › Add › Microsoft Graph › Delegated: `User.Read`, `Files.ReadWrite`,
   `offline_access` (plus `openid`, `profile`). Optionally **Grant admin consent** so staff
   aren't asked.

No client secret is needed (and none should be created for a mobile app).

## 2. Configure

```bash
cp .env.example .env.local      # then fill in the values (not committed)
```

| Variable | Meaning |
|---|---|
| `EXPO_PUBLIC_MS_CLIENT_ID` | Application (client) ID from step 1 |
| `EXPO_PUBLIC_MS_TENANT_ID` | Directory (tenant) ID (or `organizations`) |
| `EXPO_PUBLIC_ONEDRIVE_FOLDER` | Default OneDrive folder, `Igloo Receipts` if unset |
| `IGLOO_BUNDLE_ID` | iOS bundle id / Android package, e.g. `com.yourcompany.receipts` |

## 3. Run on your phone (development)

The app uses native modules (secure storage, camera) and its own sign-in link, so
use a **development build** rather than Expo Go:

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
  or publish to Google Play (internal testing track) or push via Intune.
- **iOS:** TestFlight (`eas build -p ios` then `eas submit -p ios`), Apple Business Manager
  custom app, or Intune.

## 5. On the laptop

In Igloo Expense Manager: **Tools › Phone receipts folder…** and choose
`OneDrive - <company>\Igloo Receipts` (it's chosen automatically if it exists).
New photos are imported within about 30 seconds of OneDrive syncing them. Only the
top of the folder is watched, so receipts the app files into project and
"Submitted" subfolders are never imported twice, and receipts you remove from the
list stay removed.

## Code

| File | Role |
|---|---|
| `App.tsx` | Screens: sign-in, capture + upload list, account/folder sheet |
| `src/auth.ts` | Microsoft sign-in (PKCE), token refresh, sign-out |
| `src/graph.ts` | OneDrive folder creation and upload (Microsoft Graph) |
| `src/queue.ts` | Photo processing and the persisted upload queue |
| `src/useReceipts.ts` | Upload loop: retries on reconnect and when the app reopens |
| `src/secureStorage.ts` | Chunked Keychain/Keystore storage |
| `app.config.ts` | App identity, permissions text, config from environment |

Checks: `npx tsc --noEmit`.
