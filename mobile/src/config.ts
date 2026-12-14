// Deployment settings come from EXPO_PUBLIC_* environment variables, inlined at build time:
// eas.json sets them for cloud builds, .env.local for local development.
export const config = {
  // App key of the Dropbox app (App Console › Settings). Public: PKCE needs no secret.
  appKey: process.env.EXPO_PUBLIC_DROPBOX_APP_KEY ?? '',
  // The Dropbox app's folder name: Dropbox/Apps/<name>.
  appName: process.env.EXPO_PUBLIC_DROPBOX_APP_NAME || 'Igloo Receipts',
};

export const isConfigured = () => config.appKey.length > 0;
