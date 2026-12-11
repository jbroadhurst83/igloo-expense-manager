import Constants from 'expo-constants';

type Extra = { msClientId?: string; msTenantId?: string; oneDriveFolder?: string };
const extra = (Constants.expoConfig?.extra ?? {}) as Extra;

export const config = {
  clientId: extra.msClientId ?? '',
  tenantId: extra.msTenantId || 'organizations',
  defaultFolder: extra.oneDriveFolder || 'Igloo Receipts',
};

export const isConfigured = () => config.clientId.length > 0;
