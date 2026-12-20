import { Image } from "expo-image";
import GitCompare from "lucide-react-native/icons/git-compare";
import Minus from "lucide-react-native/icons/minus";
import Plus from "lucide-react-native/icons/plus";
import RotateCcw from "lucide-react-native/icons/rotate-ccw";
import X from "lucide-react-native/icons/x";
import { useRef, useState } from "react";
import { ActivityIndicator, Animated, Modal, ScrollView, StyleSheet, Text, View, useWindowDimensions } from "react-native";
import type { GestureResponderEvent } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { formatDate } from "../../frontend/src/utils";
import { api, sessionHeaders } from "./api";
import type { WorkOrderPhoto } from "./api";
import { useAppearance } from "./appearance";
import { Button, ChoiceField, Copy, IconButton, Title } from "./ui";

const comparisonCopy = {
  tr: {
    title: "Fotoğrafları karşılaştır",
    missing: "Karşılaştırma için birer Önce ve Sonra fotoğrafı ekleyin.",
    help: "İki parmakla veya + ve − ile yakınlaştırın. Ayrıntıları görmek için fotoğrafı sürükleyin.",
    select: "Fotoğraf seç",
    closer: "Yakınlaştır",
    farther: "Uzaklaştır",
    reset: "Yakınlaştırmayı sıfırla",
    close: "Karşılaştırmayı kapat",
    failed: "Fotoğraf yüklenemedi.",
  },
  en: {
    title: "Compare photos",
    missing: "Add a Before and an After photo to compare them.",
    help: "Pinch or use + and − to zoom. Drag the photo to inspect details.",
    select: "Select photo",
    closer: "Zoom in",
    farther: "Zoom out",
    reset: "Reset zoom",
    close: "Close comparison",
    failed: "Could not load photo.",
  },
};

type Point = { x: number; y: number };
type Transform = Point & { scale: number };
type Touch = Point & { distance: number; count: number };
const fitted: Transform = { x: 0, y: 0, scale: 1 };
const maxZoom = 4;

function measureTouch(event: GestureResponderEvent): Touch | null {
  const [first, second] = event.nativeEvent.touches;
  if (!first) return null;
  if (!second) return { x: first.pageX, y: first.pageY, distance: 1, count: 1 };
  return {
    x: (first.pageX + second.pageX) / 2,
    y: (first.pageY + second.pageY) / 2,
    distance: Math.max(1, Math.hypot(first.pageX - second.pageX, first.pageY - second.pageY)),
    count: 2,
  };
}

function ZoomPhoto({ orderId, photo, session, side, height }: {
  orderId: string; photo: WorkOrderPhoto; session: string; side: string; height: number;
}) {
  const { color, language, t } = useAppearance();
  const copy = comparisonCopy[language];
  const [sourceSize, setSourceSize] = useState<{ width: number; height: number }>();
  const [viewport, setViewport] = useState({ width: 0, height: 0 });
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [animated] = useState(() => ({
    x: new Animated.Value(0), y: new Animated.Value(0), scale: new Animated.Value(1),
  }));
  const current = useRef(fitted);
  const start = useRef<{ touch: Touch; transform: Transform } | null>(null);
  const photoCenter = useRef<Point | null>(null);
  const crop = sourceSize ? Math.min(viewport.width / sourceSize.width, viewport.height / sourceSize.height) : 0;
  const imageWidth = sourceSize ? Math.round(sourceSize.width * crop) : 0;
  const imageHeight = sourceSize ? Math.round(sourceSize.height * crop) : 0;

  function apply(scale: number, x: number, y: number) {
    const limitX = Math.max(0, (imageWidth * scale - viewport.width) / 2);
    const limitY = Math.max(0, (imageHeight * scale - viewport.height) / 2);
    const next = { scale, x: Math.max(-limitX, Math.min(limitX, x)), y: Math.max(-limitY, Math.min(limitY, y)) };
    current.current = next;
    animated.scale.setValue(scale);
    animated.x.setValue(next.x);
    animated.y.setValue(next.y);
  }

  function setScale(value: number) {
    const scale = Math.max(1, Math.min(maxZoom, value));
    const factor = scale / current.current.scale;
    apply(scale, current.current.x * factor, current.current.y * factor);
    setZoom(scale);
  }

  function move(event: GestureResponderEvent) {
    const touch = measureTouch(event);
    if (!touch) return;
    const initial = start.current;
    if (!initial || touch.count !== initial.touch.count) {
      start.current = { touch, transform: current.current };
      return;
    }
    const scale = Math.max(1, Math.min(maxZoom, initial.transform.scale * touch.distance / initial.touch.distance));
    const factor = scale / initial.transform.scale;
    const anchor = photoCenter.current ?? initial.touch;
    const x = (initial.transform.x - initial.touch.x + anchor.x) * factor + touch.x - anchor.x;
    const y = (initial.transform.y - initial.touch.y + anchor.y) * factor + touch.y - anchor.y;
    apply(scale, x, y);
  }

  function endTouch() {
    start.current = null;
    photoCenter.current = null;
    setZoom(current.current.scale);
  }

  return <>
    <View style={[styles.viewport, { height, backgroundColor: color.input, borderColor: color.border }]}
      onLayout={({ nativeEvent: { layout } }) => {
        setViewport({ width: layout.width, height: layout.height });
        apply(1, 0, 0);
        setZoom(1);
      }}>
      <Animated.View pointerEvents="none" style={[StyleSheet.absoluteFill, {
        transform: [{ translateX: animated.x }, { translateY: animated.y }, { scale: animated.scale }],
      }]}>
        <Image key={retry} style={StyleSheet.absoluteFill} contentFit="contain" cachePolicy="none" allowDownscaling={false}
          accessibilityLabel={photo.caption || side}
          source={{ uri: api.photoUrl(orderId, photo.id), headers: sessionHeaders(session) }}
          onLoad={({ source }) => {
            if (source.width > 0 && source.height > 0) setSourceSize(source);
          }}
          onError={() => setFailed(true)} />
      </Animated.View>
      {sourceSize && !failed && <View style={StyleSheet.absoluteFill} collapsable={false}
        onStartShouldSetResponder={() => true}
        onResponderGrant={(event) => {
          const { pageX, pageY, locationX, locationY } = event.nativeEvent;
          photoCenter.current = { x: pageX - locationX + viewport.width / 2, y: pageY - locationY + viewport.height / 2 };
          move(event);
        }}
        onResponderStart={move} onResponderMove={move}
        onResponderTerminationRequest={() => false}
        onResponderRelease={endTouch} onResponderTerminate={endTouch} />}
      {!sourceSize && !failed && <ActivityIndicator accessibilityLabel={t("common.loading")} color={color.accent} />}
      {failed && <View style={styles.failure}>
        <Copy small>{copy.failed}</Copy>
        <Button label={t("common.refresh")} secondary onPress={() => { setFailed(false); setRetry((value) => value + 1); }} />
      </View>}
    </View>
    <View style={styles.zoomControls}>
      <IconButton icon={Minus} label={`${side} · ${copy.farther}`} disabled={!sourceSize || failed || zoom <= 1} onPress={() => setScale(zoom - 0.5)} />
      <IconButton icon={Plus} label={`${side} · ${copy.closer}`} disabled={!sourceSize || failed || zoom >= maxZoom} onPress={() => setScale(zoom + 0.5)} />
      <IconButton icon={RotateCcw} label={`${side} · ${copy.reset}`} disabled={!sourceSize || failed || zoom <= 1} onPress={() => { apply(1, 0, 0); setZoom(1); }} />
    </View>
    <Text style={[styles.zoomValue, { color: color.muted }]}>{Math.round(zoom * 100)}%</Text>
  </>;
}

function PhotoColumn({ orderId, photos, session, height }: {
  orderId: string; photos: WorkOrderPhoto[]; session: string; height: number;
}) {
  const { language, t } = useAppearance();
  const [selected, setSelected] = useState(photos[0].id);
  const photo = photos.find((image) => image.id === selected) ?? photos[0];
  const side = t(`photos.${photo.stage}`);
  const date = formatDate(photo.created_at, language, "Europe/Istanbul");
  return <View style={styles.column}>
    <Title small>{side}</Title>
    <ZoomPhoto key={photo.id} orderId={orderId} photo={photo} session={session} side={side} height={height} />
    {photos.length > 1 && <ChoiceField label={`${side} · ${comparisonCopy[language].select}`} value={photo.id}
      choices={photos.map((item, index) => ({
        value: item.id, label: `${index + 1}. ${item.caption || formatDate(item.created_at, language, "Europe/Istanbul")}`,
      }))} onChange={setSelected} />}
    <Copy small>{date}</Copy>
    {photo.caption && <Copy small>{photo.caption}</Copy>}
  </View>;
}

export function OrderPhotoComparison({ orderId, photos, session }: {
  orderId: string; photos: WorkOrderPhoto[]; session: string;
}) {
  const { color, language } = useAppearance();
  const { height } = useWindowDimensions();
  const copy = comparisonCopy[language];
  const [open, setOpen] = useState(false);
  const before = photos.filter((photo) => photo.stage === "before");
  const after = photos.filter((photo) => photo.stage === "after");
  if (!before.length || !after.length) return photos.length ? <Copy small>{copy.missing}</Copy> : null;
  const close = () => setOpen(false);
  const photoHeight = Math.max(100, Math.min(440, Math.floor(height * 0.46)));
  return <>
    <Button label={copy.title} icon={GitCompare} secondary onPress={() => setOpen(true)} />
    {open && <Modal visible animationType="fade" onRequestClose={close} supportedOrientations={["portrait", "landscape"]}>
      <SafeAreaView style={[styles.modal, { backgroundColor: color.background }]}>
        <View style={[styles.header, { borderColor: color.border }]}>
          <View style={styles.column}><Title small>{copy.title}</Title></View>
          <IconButton icon={X} label={copy.close} onPress={close} />
        </View>
        <ScrollView contentContainerStyle={styles.content}>
          <View style={styles.comparison}>
            <PhotoColumn orderId={orderId} photos={before} session={session} height={photoHeight} />
            <PhotoColumn orderId={orderId} photos={after} session={session} height={photoHeight} />
          </View>
          <Copy small>{copy.help}</Copy>
        </ScrollView>
      </SafeAreaView>
    </Modal>}
  </>;
}

const styles = StyleSheet.create({
  modal: { flex: 1 },
  header: { flexDirection: "row", alignItems: "center", padding: 14, gap: 10, borderBottomWidth: 1 },
  content: { padding: 12, gap: 12 },
  comparison: { flexDirection: "row", alignItems: "flex-start", gap: 8 },
  column: { flex: 1, minWidth: 0, gap: 8 },
  viewport: { justifyContent: "center", alignItems: "center", overflow: "hidden", borderRadius: 10, borderWidth: 1 },
  failure: { padding: 6, gap: 6 },
  zoomControls: { flexDirection: "row", justifyContent: "center", flexWrap: "wrap", gap: 4 },
  zoomValue: { textAlign: "center", fontSize: 12, fontVariant: ["tabular-nums"] },
});
