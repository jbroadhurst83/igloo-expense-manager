import Constants from 'expo-constants';

type Extra = { dropboxAppKey?: string; dropboxAppName?: string };
const extra = (Constants.expoConfig?.extra ?? {}) as Extra;

export const config = {
  // App key of the Dropbox app (App Console › Settings). Public: PKCE needs no secret.
  appKey: extra.dropboxAppKey ?? '',
  // The Dropbox app's name, which is also its folder: Dropbox/Apps/<name>.
  appName: extra.dropboxAppName || 'Igloo Receipts',
};

export const isConfigured = () => config.appKey.length > 0;
