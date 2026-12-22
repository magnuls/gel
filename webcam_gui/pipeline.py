import json

import cv2
import numpy as np
import Quartz
import Vision
from Foundation import NSData

from . import looks

SRGB = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
BGRA = Quartz.kCIFormatBGRA8
CONTEXT = Quartz.CIContext.contextWithOptions_({Quartz.kCIContextCacheIntermediates: False})
MASK_FORMAT = 1278226488
HAND = {
    "wrist": Vision.VNHumanHandPoseObservationJointNameWrist,
    "thumb": (Vision.VNHumanHandPoseObservationJointNameThumbTip, Vision.VNHumanHandPoseObservationJointNameThumbMP),
    "index": (Vision.VNHumanHandPoseObservationJointNameIndexTip, Vision.VNHumanHandPoseObservationJointNameIndexPIP),
    "middle": (Vision.VNHumanHandPoseObservationJointNameMiddleTip, Vision.VNHumanHandPoseObservationJointNameMiddlePIP),
    "ring": (Vision.VNHumanHandPoseObservationJointNameRingTip, Vision.VNHumanHandPoseObservationJointNameRingPIP),
    "little": (Vision.VNHumanHandPoseObservationJointNameLittleTip, Vision.VNHumanHandPoseObservationJointNameLittlePIP),
}


def to_ci(bgra):
    h, w = bgra.shape[:2]
    raw = np.ascontiguousarray(bgra).tobytes()
    return Quartz.CIImage.imageWithBitmapData_bytesPerRow_size_format_colorSpace_(
        NSData.dataWithBytes_length_(raw, len(raw)), w * 4, Quartz.CGSizeMake(w, h), BGRA, SRGB
    )


def render(image, w, h):
    size = image.extent().size
    if (size.width, size.height) != (w, h):
        image = image.imageByApplyingTransform_(Quartz.CGAffineTransformMakeScale(w / size.width, h / size.height))
    out = bytearray(w * h * 4)
    CONTEXT.render_toBitmap_rowBytes_bounds_format_colorSpace_(image, out, w * 4, Quartz.CGRectMake(0, 0, w, h), BGRA, SRGB)
    return np.frombuffer(out, np.uint8).reshape(h, w, 4)


def request(cls):
    return cls.alloc().initWithCompletionHandler_(None)


def apply(image, name, **params):
    return image.imageByApplyingFilter_withInputParameters_(
        name, {"input" + k: v for k, v in params.items()}
    )


def fill(image, w, h):
    e = image.extent()
    scale = max(w / e.size.width, h / e.size.height)
    image = image.imageByApplyingTransform_(Quartz.CGAffineTransformMakeScale(scale, scale))
    e = image.extent()
    dx = (w - e.size.width) / 2 - e.origin.x
    dy = (h - e.size.height) / 2 - e.origin.y
    return image.imageByApplyingTransform_(
        Quartz.CGAffineTransformMakeTranslation(dx, dy)
    ).imageByCroppingToRect_(Quartz.CGRectMake(0, 0, w, h))


def solid(color, w, h):
    c = Quartz.CIColor.colorWithRed_green_blue_(*(v / 255 for v in looks.rgb_bytes(color)))
    return Quartz.CIImage.imageWithColor_(c).imageByCroppingToRect_(Quartz.CGRectMake(0, 0, w, h))


def crop_rect(iw, ih, ow, oh, zoom, cx, cy):
    width = min(iw, ih * ow / oh) / zoom
    height = width * oh / ow
    x = min(max(cx * iw - width / 2, 0), iw - width)
    y = min(max(cy * ih - height / 2, 0), ih - height)
    return x, y, width, height


def name_gesture(up, thumb_high):
    fingers = tuple(up[k] for k in ("index", "middle", "ring", "little"))
    if fingers == (False,) * 4:
        return "👍" if up["thumb"] and thumb_high else None
    return {
        (True, True, False, False): "✌️",
        (True, True, True, True): "👋",
        (True, False, False, False): "☝️",
        (True, False, False, True): "🤘",
    }.get(fingers)


class Pipeline:
    def __init__(self):
        self.sequence = Vision.VNSequenceRequestHandler.alloc().init()
        self.person = request(Vision.VNGeneratePersonSegmentationRequest)
        self.person.setQualityLevel_(1)
        self.person.setOutputPixelFormat_(MASK_FORMAT)
        self.faces = request(Vision.VNDetectFaceRectanglesRequest)
        self.hands = request(Vision.VNDetectHumanHandPoseRequest)
        self.hands.setMaximumHandCount_(2)
        self.cubes = {}
        self.count = 0
        self.center = np.array([0.5, 0.5])
        self.target = np.array([0.5, 0.5])
        self.zoom = self.target_zoom = 1.0
        self.previous = None
        self.path = np.zeros(2)
        self.smooth = np.zeros(2)
        self.gain = 1.0
        self.gestures = []
        self.image_cache = ("", None)

    def cached(self, kind, args, build):
        key = kind + json.dumps(args, sort_keys=True)
        if self.cubes.get(kind, ("",))[0] != key:
            self.cubes[kind] = (key, NSData.dataWithData_(build()))
        return self.cubes[kind][1]

    def follow(self, image, mode):
        if self.count % 3 == 0:
            self.sequence.performRequests_onCIImage_error_([self.faces], image, None)
            found = [f.boundingBox() for f in self.faces.results() or []]
            if found:
                box = max(found, key=lambda b: b.size.width * b.size.height)
                x = box.origin.x + box.size.width / 2
                y = box.origin.y + box.size.height / 2
                if mode == "Follow and zoom":
                    self.target_zoom = float(np.clip(0.3 / max(box.size.height, 0.01), 1, 3))
                    goal = np.array([x, y - box.size.height * 0.35])
                else:
                    self.target_zoom = 1.3
                    goal = np.array([x, 0.5])
                if np.abs(goal - self.target).max() > 0.03:
                    self.target = goal
        self.center += (self.target - self.center) * 0.07
        self.zoom += (self.target_zoom - self.zoom) * 0.05

    def steady(self, image):
        gray = cv2.cvtColor(render(image, 320, 180), cv2.COLOR_BGRA2GRAY).astype(np.float32)
        if self.previous is not None:
            shift, response = cv2.phaseCorrelate(self.previous, gray)
            if response > 0.2 and max(map(abs, shift)) < 20:
                self.path += np.array(shift) / (320, 180)
        self.previous = gray
        self.smooth += (self.path - self.smooth) * 0.08
        return np.clip(self.path - self.smooth, -0.04, 0.04)

    def frame(self, image, w, h, framing):
        turns = framing["rotate"] // 90 % 4
        if turns:
            image = image.imageByApplyingOrientation_((1, 6, 3, 8)[turns])
        if framing["mirror"]:
            image = image.imageByApplyingOrientation_(2)
        size = image.extent().size
        iw, ih = size.width, size.height
        zoom = framing["zoom"] / 100
        cx, cy = 0.5 + framing["x"] / 200, 0.5 - framing["y"] / 200
        if framing["auto"] != "Off":
            self.follow(image, framing["auto"])
            zoom, (cx, cy) = max(zoom, self.zoom), self.center
        if framing["stabilize"]:
            dx, dy = self.steady(image)
            zoom, cx, cy = max(zoom, 1.1), cx + dx, cy - dy
        x, y, cw, ch = crop_rect(iw, ih, w, h, zoom, cx, cy)
        move = Quartz.CGAffineTransformMakeTranslation(-x, -y)
        scale = Quartz.CGAffineTransformMakeScale(w / cw, h / ch)
        return (
            image.imageByClampingToExtent()
            .imageByApplyingTransform_(Quartz.CGAffineTransformConcat(move, scale))
            .imageByCroppingToRect_(Quartz.CGRectMake(0, 0, w, h))
        )

    def mask(self, image, w, h):
        self.sequence.performRequests_onCIImage_error_([self.person], image, None)
        found = self.person.results()
        if not found:
            return None
        mask = Quartz.CIImage.imageWithCVPixelBuffer_(found[0].pixelBuffer())
        size = mask.extent().size
        return mask.imageByApplyingTransform_(
            Quartz.CGAffineTransformMakeScale(w / size.width, h / size.height)
        )

    def read_hands(self, image):
        if self.count % 4:
            return
        self.sequence.performRequests_onCIImage_error_([self.hands], image, None)
        self.gestures = []
        for hand in self.hands.results() or []:
            points, _ = hand.recognizedPointsForJointsGroupName_error_(
                Vision.VNHumanHandPoseObservationJointsGroupNameAll, None
            )
            spots = {k: np.array([p.location().x, p.location().y]) for k, p in (points or {}).items() if p.confidence() > 0.3}
            wrist = spots.get(HAND["wrist"])
            joints = {k: v for k, v in HAND.items() if k != "wrist"}
            if wrist is None or any(j not in spots for pair in joints.values() for j in pair):
                continue
            reach = lambda j: np.linalg.norm(spots[j] - wrist)
            up = {k: reach(tip) > reach(mid) * 1.15 for k, (tip, mid) in joints.items()}
            thumb = spots[HAND["thumb"][0]]
            high = thumb[1] > max(spots[HAND["index"][1]][1], wrist[1])
            emoji = name_gesture(up, high)
            if emoji:
                top = max(p[1] for p in spots.values())
                self.gestures.append((emoji, float(np.mean([p[0] for p in spots.values()])), 1 - float(top)))

    def backdrop_image(self, path):
        if self.image_cache[0] != path:
            data = cv2.imread(path)
            self.image_cache = (path, None if data is None else to_ci(cv2.cvtColor(data, cv2.COLOR_BGR2BGRA)))
        return self.image_cache[1]

    def process(self, raw, w, h, look, framing, backdrop, luts=(), behind=None, gestures=False):
        self.count += 1
        image = self.frame(raw, w, h, framing)
        area = Quartz.CGRectMake(0, 0, w, h)
        if gestures:
            self.read_hands(image)
        else:
            self.gestures = []
        mode, amount = backdrop["mode"], backdrop["amount"] / 100
        need = mode in ("Lens blur", "Privacy blur", "Replace") or behind is not None or look["spotlight"] or look["retouch"]
        mask = self.mask(image, w, h) if need else None

        if look["lowlight"]:
            mean = float(render(raw, 32, 18)[..., :3].mean()) / 255
            goal = float(np.clip(np.log(0.45) / np.log(np.clip(mean, 0.02, 0.98)), 0.45, 1))
            self.gain += (goal - self.gain) * 0.05
            image = apply(image, "CIGammaAdjust", Power=self.gain)
            image = apply(image, "CINoiseReduction", NoiseLevel=0.02 * (1 - self.gain), Sharpness=0.4)
        plain = image
        if look["retouch"] and mask is not None:
            s = look["retouch"] / 100
            soft = apply(image.imageByClampingToExtent(), "CINoiseReduction", NoiseLevel=0.02 + 0.08 * s, Sharpness=0.2)
            soft = soft.imageByCroppingToRect_(area)
            image = apply(soft, "CIBlendWithMask", BackgroundImage=image, MaskImage=mask)
        if look["spotlight"] and mask is not None:
            s = look["spotlight"] / 100
            image = apply(image, "CIExposureAdjust", EV=1.3 * s)
            image = apply(image, "CIBlendWithMask", BackgroundImage=apply(plain, "CIExposureAdjust", EV=-0.5 * s), MaskImage=mask)

        back = None
        if mode == "Lens blur":
            back = apply(plain.imageByClampingToExtent(), "CIBokehBlur", Radius=2 + 38 * amount * h / 1080, RingAmount=0.3, RingSize=0.1, Softness=1)
        elif mode == "Privacy blur":
            back = apply(plain.imageByClampingToExtent(), "CIGaussianBlur", Radius=(20 + 80 * amount) * h / 1080)
        elif mode in ("Replace", "Green screen"):
            picture = self.backdrop_image(backdrop["image"]) if backdrop["image"] else None
            back = fill(picture, w, h) if picture is not None else solid(backdrop["color"], w, h)
        if back is None and behind is not None:
            back = plain
        if back is not None:
            back = back.imageByCroppingToRect_(area)
            if behind is not None:
                back = apply(to_ci(behind), "CISourceOverCompositing", BackgroundImage=back)
            if mode == "Green screen":
                args = [backdrop[k] for k in ("hue", "similarity", "min_saturation", "min_brightness")]
                data = self.cached("key", args, lambda: looks.key_cube(*args))
                cut = apply(image, "CIColorCubeWithColorSpace", CubeDimension=looks.SIZE, CubeData=data, ColorSpace=SRGB)
                image = apply(cut, "CISourceOverCompositing", BackgroundImage=back)
            elif mask is not None:
                image = apply(image, "CIBlendWithMask", BackgroundImage=back, MaskImage=mask)

        if look["sharpness"]:
            image = apply(image, "CISharpenLuminance", Sharpness=look["sharpness"] / 60)
        data = self.cached("look", [look, list(luts), looks.forgotten], lambda: looks.cube(look, luts))
        image = apply(image, "CIColorCubeWithColorSpace", CubeDimension=looks.SIZE, CubeData=data, ColorSpace=SRGB)
        return render(image, w, h)
