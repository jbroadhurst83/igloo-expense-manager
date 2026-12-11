import { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  FlatList,
  Image,
  Modal,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { useNetworkState } from 'expo-network';
import { Profile, signIn, signOut, storedProfile } from './src/auth';
import { config, isConfigured } from './src/config';
import { cleanFolder } from './src/graph';
import { Receipt } from './src/queue';
import { colors, radius } from './src/theme';
import { useReceipts } from './src/useReceipts';

const logo = require('./assets/igloo-logo-white.png');

function confirm(title: string, message: string, action: string, onYes: () => void) {
  if (Platform.OS === 'web') {
    if (globalThis.confirm?.(`${title}\n\n${message}`)) onYes();
    return;
  }
  Alert.alert(title, message, [
    { text: 'Cancel', style: 'cancel' },
    { text: action, style: 'destructive', onPress: onYes },
  ]);
}

function Pill({ label, onPress, kind = 'primary', disabled, big }: {
  label: string; onPress: () => void; kind?: 'primary' | 'secondary' | 'light' | 'link'; disabled?: boolean; big?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      disabled={disabled}
      style={({ pressed }) => [styles.pill, styles[`pill_${kind}`], big && styles.pillBig, (pressed || disabled) && { opacity: 0.7 }]}
    >
      <Text style={[styles.pillText, styles[`pillText_${kind}`], big && styles.pillTextBig]}>{label}</Text>
    </Pressable>
  );
}

function SignInScreen({ onSignedIn, note }: { onSignedIn: (p: Profile) => void; note?: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const go = async () => {
    setBusy(true);
    setError('');
    try {
      onSignedIn(await signIn());
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Sign-in failed.');
    } finally {
      setBusy(false);
    }
  };
  return (
    <SafeAreaView style={styles.hero}>
      <StatusBar style="light" />
      <View style={styles.heroBody}>
        <Image source={logo} style={styles.heroLogo} resizeMode="contain" />
        <Text style={styles.heroTitle}>Igloo Receipts</Text>
        <Text style={styles.heroText}>
          Photograph a receipt and it goes straight to your OneDrive, ready for Igloo Expense Manager on your laptop.
        </Text>
        {note ? <Text style={styles.heroNote}>{note}</Text> : null}
        {isConfigured() ? (
          busy ? <ActivityIndicator color={colors.white} /> : <Pill label="Sign in with Microsoft" kind="light" big onPress={go} />
        ) : (
          <Text style={styles.heroError}>
            This build has no Microsoft app ID yet. Set EXPO_PUBLIC_MS_CLIENT_ID (see mobile/README.md).
          </Text>
        )}
        {error ? <Text style={styles.heroError}>{error}</Text> : null}
      </View>
    </SafeAreaView>
  );
}

const STATUS: Record<Receipt['status'], { label: string; color: string }> = {
  waiting: { label: 'Waiting', color: colors.warn },
  uploading: { label: 'Uploading…', color: colors.blue },
  uploaded: { label: 'In OneDrive', color: colors.ok },
  failed: { label: 'Not uploaded', color: colors.error },
};

function when(ms: number) {
  const d = new Date(ms);
  const today = new Date().toDateString() === d.toDateString();
  const time = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  return today ? `Today ${time}` : `${d.toLocaleDateString([], { day: 'numeric', month: 'short' })} ${time}`;
}

function ReceiptRow({ r, onRetry, onRemove }: { r: Receipt; onRetry: () => void; onRemove: () => void }) {
  const s = STATUS[r.status];
  return (
    <View style={styles.row}>
      <Image source={{ uri: r.localUri }} style={styles.thumb} />
      <View style={{ flex: 1 }}>
        <Text style={styles.rowTitle}>{when(r.createdAt)}</Text>
        <Text style={styles.rowSub} numberOfLines={1} ellipsizeMode="middle">{r.uploadedName || r.fileName}</Text>
        {r.error && r.status !== 'uploaded' ? (
          <Text style={[styles.rowError, r.status === 'waiting' && { color: colors.muted }]} numberOfLines={2}>{r.error}</Text>
        ) : null}
      </View>
      <View style={{ alignItems: 'flex-end', gap: 6 }}>
        <View style={[styles.chip, { borderColor: s.color }]}>
          <Text style={[styles.chipText, { color: s.color }]}>{s.label}</Text>
        </View>
        {r.status === 'failed' ? <Pill label="Retry" kind="link" onPress={onRetry} /> : null}
        {r.status === 'failed' || r.status === 'waiting' ? <Pill label="Delete" kind="link" onPress={onRemove} /> : null}
      </View>
    </View>
  );
}

function Settings({ visible, onClose, profile, folder, onFolder, onSignOut, pending }: {
  visible: boolean; onClose: () => void; profile: Profile; folder: string; onFolder: (f: string) => void;
  onSignOut: () => void; pending: number;
}) {
  const [text, setText] = useState(folder);
  const [error, setError] = useState('');
  useEffect(() => { setText(folder); setError(''); }, [folder, visible]);
  const saveFolder = () => {
    const f = cleanFolder(text);
    if (!f) return setError('Use a folder name without " * : < > ? | \\');
    onFolder(f);
    onClose();
  };
  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onClose}>
      <View style={styles.sheetBackdrop}>
        <View style={styles.sheet}>
          <Text style={styles.section}>Account</Text>
          <Text style={styles.sheetName}>{profile.name || 'Signed in'}</Text>
          {profile.email ? <Text style={styles.muted}>{profile.email}</Text> : null}
          <Text style={[styles.section, { marginTop: 20 }]}>OneDrive folder</Text>
          <TextInput
            value={text}
            onChangeText={setText}
            style={styles.input}
            autoCapitalize="words"
            autoCorrect={false}
            accessibilityLabel="OneDrive folder"
          />
          <Text style={styles.help}>
            Photos are saved to this folder in your OneDrive. In Igloo Expense Manager on your laptop, choose the same
            folder under Tools › Phone receipts folder.
          </Text>
          {error ? <Text style={styles.rowError}>{error}</Text> : null}
          <View style={styles.sheetButtons}>
            <Pill label="Sign out" kind="secondary" onPress={() => {
              const extra = pending ? `\n\n${pending} receipt(s) not uploaded yet will be deleted from this phone.` : '';
              confirm('Sign out', `Sign out of Microsoft on this phone?${extra}`, 'Sign out', onSignOut);
            }} />
            <View style={{ flex: 1 }} />
            <Pill label="Cancel" kind="link" onPress={onClose} />
            <Pill label="Save" onPress={saveFolder} />
          </View>
        </View>
      </View>
    </Modal>
  );
}

function MainScreen({ profile, onSignedOut, onSessionExpired }: {
  profile: Profile; onSignedOut: () => void; onSessionExpired: () => void;
}) {
  const q = useReceipts(profile.email.toLowerCase() || profile.name, config.defaultFolder, onSessionExpired);
  const net = useNetworkState();
  const [settings, setSettings] = useState(false);
  const [working, setWorking] = useState(false);
  const offline = net.isConnected === false || net.isInternetReachable === false;

  const capture = async (fromLibrary: boolean) => {
    const perm = fromLibrary
      ? await ImagePicker.requestMediaLibraryPermissionsAsync()
      : await ImagePicker.requestCameraPermissionsAsync();
    if (!perm.granted) {
      Alert.alert(
        fromLibrary ? 'Photos access needed' : 'Camera access needed',
        'Allow access in your phone’s Settings to add receipts.',
      );
      return;
    }
    const opts: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 1, exif: false };
    const res = fromLibrary
      ? await ImagePicker.launchImageLibraryAsync({ ...opts, allowsMultipleSelection: true, selectionLimit: 20 })
      : await ImagePicker.launchCameraAsync(opts);
    if (res.canceled || !res.assets?.length) return;
    setWorking(true);
    try {
      await q.add(res.assets.map((a) => ({ uri: a.uri, width: a.width, height: a.height })));
    } catch {
      Alert.alert('Couldn’t save that photo', 'Please try again.');
    } finally {
      setWorking(false);
    }
  };

  const initials = (profile.name || profile.email || '?').split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase();
  const failed = q.items.filter((r) => r.status === 'failed').length;

  return (
    <View style={{ flex: 1, backgroundColor: colors.bg }}>
      <StatusBar style="light" />
      <SafeAreaView edges={['top']} style={{ backgroundColor: colors.navy }}>
        <View style={styles.brand}>
          <Image source={logo} style={styles.brandLogo} resizeMode="contain" />
          <Text style={styles.brandTitle}>Receipts</Text>
          <Pressable accessibilityLabel="Account and settings" onPress={() => setSettings(true)} style={styles.avatar}>
            <Text style={styles.avatarText}>{initials}</Text>
          </Pressable>
        </View>
      </SafeAreaView>

      <FlatList
        data={q.items}
        keyExtractor={(r) => r.id}
        contentContainerStyle={{ padding: 16, paddingBottom: 40 }}
        ListHeaderComponent={
          <View>
            <View style={styles.card}>
              <Pill label="Take a Photo" big onPress={() => capture(false)} disabled={working} />
              <Pill label="Choose from Photos" kind="secondary" onPress={() => capture(true)} disabled={working} />
              <Text style={styles.dest}>
                Saving to <Text style={{ fontWeight: '700', color: colors.navy }}>OneDrive › {q.folder}</Text>
              </Text>
              {working ? <ActivityIndicator color={colors.blue} /> : null}
            </View>
            {offline ? (
              <View style={[styles.banner, { borderColor: colors.warn }]}>
                <Text style={{ color: colors.warn }}>You’re offline. Receipts will upload when you’re back online.</Text>
              </View>
            ) : null}
            {failed > 1 ? (
              <View style={[styles.banner, { borderColor: colors.error, flexDirection: 'row', alignItems: 'center' }]}>
                <Text style={{ color: colors.error, flex: 1 }}>{failed} receipts weren’t uploaded.</Text>
                <Pill label="Retry all" kind="link" onPress={() => q.retry()} />
              </View>
            ) : null}
            {q.items.length ? <Text style={[styles.section, { marginTop: 22, marginBottom: 8 }]}>Recent</Text> : null}
          </View>
        }
        ListEmptyComponent={
          q.ready ? (
            <Text style={[styles.help, { textAlign: 'center', marginTop: 28 }]}>
              No receipts yet. Take a photo and it will appear here, then in Igloo Expense Manager on your laptop.
            </Text>
          ) : undefined
        }
        renderItem={({ item }) => (
          <ReceiptRow
            r={item}
            onRetry={() => q.retry(item.id)}
            onRemove={() => confirm('Delete receipt', 'Delete this photo from the phone? It hasn’t been uploaded.', 'Delete', () => q.remove(item.id))}
          />
        )}
      />

      <Settings
        visible={settings}
        onClose={() => setSettings(false)}
        profile={profile}
        folder={q.folder}
        onFolder={q.setFolder}
        pending={q.pending}
        onSignOut={async () => {
          setSettings(false);
          await q.clearAll();
          await signOut();
          onSignedOut();
        }}
      />
    </View>
  );
}

export default function App() {
  const [state, setState] = useState<{ loading: boolean; profile: Profile | null; note?: string }>({ loading: true, profile: null });

  useEffect(() => {
    storedProfile().then((profile) => setState({ loading: false, profile }));
  }, []);

  const expired = useCallback(
    () => setState({ loading: false, profile: null, note: 'Your Microsoft sign-in has expired. Sign in again to upload waiting receipts.' }),
    [],
  );

  return (
    <SafeAreaProvider>
      {state.loading ? (
        <View style={[styles.hero, { justifyContent: 'center' }]}><ActivityIndicator color={colors.white} /></View>
      ) : state.profile ? (
        <MainScreen
          profile={state.profile}
          onSignedOut={() => setState({ loading: false, profile: null })}
          onSessionExpired={expired}
        />
      ) : (
        <SignInScreen note={state.note} onSignedIn={(profile) => setState({ loading: false, profile })} />
      )}
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  hero: { flex: 1, backgroundColor: colors.navy },
  heroBody: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 32, gap: 18 },
  heroLogo: { width: 96, height: 96 },
  heroTitle: { color: colors.white, fontSize: 28, fontWeight: '700' },
  heroText: { color: colors.blueLight, fontSize: 16, textAlign: 'center', lineHeight: 22, marginBottom: 12 },
  heroNote: { color: colors.white, textAlign: 'center' },
  heroError: { color: '#ffb4b4', textAlign: 'center' },
  brand: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 10, gap: 10 },
  brandLogo: { width: 58, height: 34 },
  brandTitle: { color: colors.white, fontSize: 19, fontWeight: '600', flex: 1 },
  avatar: { width: 36, height: 36, borderRadius: 18, backgroundColor: colors.blue, alignItems: 'center', justifyContent: 'center' },
  avatarText: { color: colors.white, fontWeight: '700' },
  card: { backgroundColor: colors.white, borderRadius: radius.card, borderWidth: 1, borderColor: colors.line, padding: 18, gap: 12 },
  dest: { color: colors.muted, textAlign: 'center', marginTop: 4 },
  banner: { marginTop: 12, padding: 12, borderRadius: radius.field, borderWidth: 1, backgroundColor: colors.white },
  section: { color: colors.navy, fontWeight: '700', fontSize: 12, letterSpacing: 1, textTransform: 'uppercase' },
  pill: { borderRadius: radius.pill, paddingVertical: 11, paddingHorizontal: 20, alignItems: 'center', justifyContent: 'center' },
  pillBig: { paddingVertical: 16 },
  pill_primary: { backgroundColor: colors.blue },
  pill_secondary: { backgroundColor: colors.white, borderWidth: 1, borderColor: colors.line },
  pill_light: { backgroundColor: colors.white, alignSelf: 'stretch' },
  pill_link: { paddingVertical: 4, paddingHorizontal: 8 },
  pillText: { fontSize: 15, fontWeight: '600' },
  pillTextBig: { fontSize: 17 },
  pillText_primary: { color: colors.white },
  pillText_secondary: { color: colors.ink },
  pillText_light: { color: colors.navy },
  pillText_link: { color: colors.blue, textDecorationLine: 'underline', fontWeight: '500' },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, backgroundColor: colors.white, borderRadius: radius.card, borderWidth: 1, borderColor: colors.line, padding: 10, marginBottom: 8 },
  thumb: { width: 48, height: 64, borderRadius: 6, backgroundColor: colors.line },
  rowTitle: { color: colors.ink, fontWeight: '600' },
  rowSub: { color: colors.muted, fontSize: 13, marginTop: 2 },
  rowError: { color: colors.error, fontSize: 13, marginTop: 4 },
  chip: { borderWidth: 1, borderRadius: radius.pill, paddingHorizontal: 10, paddingVertical: 3 },
  chipText: { fontSize: 12, fontWeight: '600' },
  muted: { color: colors.muted },
  help: { color: colors.muted, fontSize: 13, lineHeight: 18, marginTop: 6 },
  input: { borderWidth: 1, borderColor: colors.line, borderRadius: radius.field, padding: 10, marginTop: 8, fontSize: 16, color: colors.ink },
  sheetBackdrop: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(0,32,50,0.45)' },
  sheet: { backgroundColor: colors.white, borderTopLeftRadius: 16, borderTopRightRadius: 16, padding: 20, paddingBottom: 36 },
  sheetName: { fontSize: 17, fontWeight: '600', color: colors.ink, marginTop: 6 },
  sheetButtons: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 22 },
});
