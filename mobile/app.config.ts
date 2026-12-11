import type { ExpoConfig } from 'expo/config';

// Deployment settings come from the environment (see .env.example and README.md),
// so nothing company-specific is baked into the code.
const env = process.env;
const bundleId = env.IGLOO_BUNDLE_ID || 'com.example.iglooreceipts';

const config: ExpoConfig = {
  name: 'Igloo Receipts',
  slug: 'igloo-receipts',
  scheme: 'iglooreceipts',
  version: '0.1.0',
  orientation: 'portrait',
  icon: './assets/icon.png',
  userInterfaceStyle: 'light',
  ios: {
    bundleIdentifier: bundleId,
    supportsTablet: false,
    infoPlist: {
      NSCameraUsageDescription: 'Igloo Receipts uses the camera to photograph your receipts.',
      NSPhotoLibraryUsageDescription: 'Igloo Receipts lets you pick receipt photos you already took.',
    },
  },
  android: {
    package: bundleId,
    adaptiveIcon: {
      backgroundColor: '#002032',
      foregroundImage: './assets/android-icon-foreground.png',
      backgroundImage: './assets/android-icon-background.png',
      monochromeImage: './assets/android-icon-monochrome.png',
    },
    predictiveBackGestureEnabled: false,
  },
  web: { favicon: './assets/favicon.png' },
  plugins: [
    'expo-web-browser',
    'expo-secure-store',
    ['expo-splash-screen', { image: './assets/splash-icon.png', backgroundColor: '#002032', imageWidth: 160 }],
    [
      'expo-image-picker',
      {
        cameraPermission: 'Igloo Receipts uses the camera to photograph your receipts.',
        photosPermission: 'Igloo Receipts lets you pick receipt photos you already took.',
      },
    ],
  ],
  extra: {
    // Azure app registration (public client, no secret). Required.
    msClientId: env.EXPO_PUBLIC_MS_CLIENT_ID || '',
    // Directory (tenant) id, or "organizations" for any work or school account.
    msTenantId: env.EXPO_PUBLIC_MS_TENANT_ID || 'organizations',
    // OneDrive folder the photos go to; the desktop app watches the synced copy.
    oneDriveFolder: env.EXPO_PUBLIC_ONEDRIVE_FOLDER || 'Igloo Receipts',
  },
};

export default config;
