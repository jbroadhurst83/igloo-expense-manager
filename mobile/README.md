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

Permissions asked: `account_info.read` (show who is signed in), `files.metadata.read`
(see which photos are still in the folder), `files.content.write` (save and delete photos
in the app folder).

**Deleting receipts.** Tap **Delete** on any receipt in the phone app (it warns that this
can't be undone): the photo is deleted from the phone and from Dropbox, and Igloo Expense
Manager drops it from its list if it hasn't been sent to Perk yet. Deleting an unsent phone
receipt in Igloo Expense Manager (**Remove**) deletes it from Dropbox too, and the phone app
drops it the next time it's opened (or pull down on the list to check now).

## 1. One-time: create the Dropbox app (5 minutes, no admin rights)

1. Go to the [Dropbox App Console](https://www.dropbox.com/developers/apps) and sign in
   with any Dropbox account (yours is fine) › **Create app**.
   - API: **Scoped access**. Access: **App folder**.
   - Name: `Igloo Receipts` (names are unique across Dropbox; if it's taken, pick another
     and set `EXPO_PUBLIC_DROPBOX_APP_NAME`, or keep the folder name below).
2. **Permissions** tab: tick `files.metadata.read` and `files.content.write` (and keep
   `account_info.read`) › **Submit**.
3. **Settings** tab:
   - **App folder name**: `Igloo Receipts` (this is the folder the laptop watches).
   - **OAuth 2 › Redirect URIs**: add `iglooreceipts://auth`.
   - **Allow public clients (Implicit Grant & PKCE)**: *Allow*.
   - **Development users**: click **Enable additional users** so colleagues can sign in
     (up to 500 users without applying for production).
   - Copy the **App key** (not the secret; the app never uses the secret).

## 2. Configure

The app key and folder name are set in `eas.json` (`build.base.env`) for cloud builds.
For local development, copy `.env.example` to `.env.local` and fill in the same values.

| Variable | Meaning |
|---|---|
| `EXPO_PUBLIC_DROPBOX_APP_KEY` | App key from step 1 (public; not the secret) |
| `EXPO_PUBLIC_DROPBOX_APP_NAME` | App folder name, `Igloo Receipts` if unset |

The Android package / iOS bundle id is `com.igloovision.receipts` in `app.json`.

## 3. Install on an Android phone (Windows laptop)

1. Install [Node.js LTS](https://nodejs.org) (accept the defaults) and create a free
   account at [expo.dev](https://expo.dev/signup).
2. Get the code: on GitHub, open the branch, **Code › Download ZIP**, and unzip it (or `git clone`).
3. Open **Command Prompt** in the `mobile` folder and run:

   ```bat
   npm install
   npx eas-cli@latest login
   npx eas-cli@latest build --platform android --profile preview
   ```

   Answer **Yes** when it offers to create the project and to generate an Android keystore.
   The build runs in Expo's cloud (about 10–20 minutes) and ends with a link and QR code.
4. On the phone, open that link (or scan the QR code), download the `.apk` and open it.
   Android will ask to allow installs from your browser: allow it, then **Install**.
5. Open **Igloo Receipts**, tap **Sign in with Dropbox**, and take a photo.

To update later, run the same `build` command again and install the new APK over the old one.

For iOS you need an Apple Developer account ($99/yr); then `--platform ios` (TestFlight or
registered devices via `npx eas-cli@latest device:create`).

Developing with live reload instead: `npx eas-cli@latest build -p android --profile development`,
install that APK, then `npx expo start --dev-client`. Layout-only check in a browser:
`npx expo start --web`.

## 4. Distribute to staff

- **Android:** `eas build --profile preview --platform android` gives an APK link to share,
  or publish to Google Play (internal testing track).
- **iOS:** TestFlight (`eas build -p ios` then `eas submit -p ios`), Apple Business Manager
  custom app.

## 5. On the laptop

Install the Dropbox desktop app and sign in with the same Dropbox account. Igloo Expense
Manager finds `Dropbox\Apps\Igloo Receipts` by itself once it exists (it appears after the
phone app's first upload). iPhone users (no app yet) use **File › Add Folder…** instead.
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
| `app.json`, `eas.json` | App identity and permissions text; build profiles and Dropbox settings |

Checks: `npx tsc --noEmit`.
