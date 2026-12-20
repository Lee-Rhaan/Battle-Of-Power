#ifdef GL_ES
uniform bool bopSmooth;
// Contour strength, contrast, chroma and horizontal light direction.
// A zero contour selects the unmodified draw path for non-fighter sprites.
uniform vec4 bopGrade;
uniform vec4 bopCel;
uniform vec4 bopRadiance;

// All reconstruction uses premultiplied colors. R8 texels are indices, not
// intensities. Each neighbor needs its own lookup in the selected costume.
vec4 bopSample(vec2 pixel, vec2 extent) {
    vec2 address = clamp(pixel, vec2(0.0), extent - 1.0);
    vec4 raw = texelFetch(tex, ivec2(bopRegion.xy + address), 0);
    if (isRgba) return mask == -1 ? vec4(raw.rgb, 1.0) : raw;
    vec4 color = texture(pal, vec2(raw.r * 0.9966, 0.5));
    if (mask == -1) color.a = 1.0;
    return vec4(color.rgb * color.a, color.a);
}

vec4 bopBilinear(vec4 a, vec4 b, vec4 c, vec4 d, vec2 weight) {
    return mix(mix(a, b, weight.x), mix(c, d, weight.x), weight.y);
}

vec4 bopResolve(vec2 uv) {
    vec2 extent = bopRegion.zw;
    vec2 pixel = uv * extent - 0.5;
    vec2 base = floor(pixel);
    vec2 blend = smoothstep(vec2(0.08), vec2(0.92), fract(pixel));
    vec4 color = bopBilinear(bopSample(base, extent), bopSample(base + vec2(1, 0), extent),
                             bopSample(base + vec2(0, 1), extent), bopSample(base + vec2(1), extent), blend);
    return vec4(color.rgb / max(color.a, 0.001), color.a);
}

const vec3 bopLuma = vec3(0.24, 0.66, 0.10);
float bopDelta(vec4 x, vec4 y) {
    vec4 diff = abs(x - y);
    return dot(diff.rgb, bopLuma) + diff.a;
}

// Find a continuous stroke across a source cell. A pair of similarly
// colored diagonals is ambiguous, so use their surrounding colors to
// distinguish a thin line from a checkerboard. Avoid bridging across eyes.
vec4 bopContour(vec4 a, vec4 b, vec4 c, vec4 d, vec2 f, float width, float context) {
    vec2 weight = smoothstep(vec2(0.5 - width), vec2(0.5 + width), f);
    vec4 grid = bopBilinear(a, b, c, d, weight);
    float crossCost = bopDelta(a, d) - bopDelta(b, c);
    crossCost += context * (1.0 - smoothstep(0.0, 0.22, abs(crossCost)));
    if (crossCost < 0.0) {
        vec4 swap = a; a = b; b = swap;
        swap = c; c = d; d = swap;
        f.x = 1.0 - f.x;
    }
    // Piecewise linear coverage perpendicular to the stroke, with
    // matched weights on all four cell edges. Smooth the inside of the
    // stroke gently to keep narrow strokes and highlights at small scales.
    vec2 edge = min(f, 1.0 - f);
    float distance = f.x + f.y - 1.0;
    float band = width * (1.0 + 0.4 * min(edge.x, edge.y));
    float coverage = smoothstep(0.5 - band, 0.5 + band, abs(distance));
    float t = (f.y - max(0.0, distance)) / max(0.0001, 1.0 - abs(distance));
    vec4 stroke = mix(b, c, smoothstep(0.08, 0.92, t));
    vec4 reconstructed = mix(stroke, distance < 0.0 ? a : d, coverage);
    float certainty = smoothstep(0.025, 0.21, abs(crossCost));
    float agreement = 1.0 - smoothstep(0.04, 0.38, bopDelta(b, c));
    float join = mix(0.54, 1.0, agreement);
    return mix(grid, reconstructed, certainty * join * min(1.0, bopGrade.x + agreement * 0.24));
}

vec3 bopShade(vec3 rgb, float height, vec2 normal, float ridge) {
    float luma = dot(rgb, bopLuma);
    vec3 pigment = mix(vec3(luma), rgb, bopGrade.z);
    // Keep the second and third darkest paint bands legible against ink.
    // A channel-wise lift retains black outlines and saturated highlights.
    pigment += pigment * (1.0 - pigment) * (0.28 + 0.12 * bopGrade.y);
    float light = dot(normal, vec2(bopGrade.w * 0.78, -0.63));
    // Separate planes of cel paint with a warm key and a cooler shadow.
    // Gate the internal light by pigment so eyelashes and ink stay dark.
    float paint = smoothstep(0.035, 0.32, luma);
    float rim = smoothstep(0.08, 0.92, light);
    float highlight = smoothstep(0.08, 0.55, ridge) * paint;
    float shadow = smoothstep(0.06, 0.65, -ridge) * paint;
    float sky = 0.085 - 0.15 * height;
    vec3 shade = vec3(0.19, 0.145, 0.075) * shadow;
    vec3 key = mix(bopRadiance.rgb, vec3(1.0, 0.92, 0.79), 0.42);
    vec3 fill = bopRadiance.rgb * (rim * 0.50 + bopRadiance.a);
    fill += key * (highlight * 0.31);
    return clamp(pigment * (1.0 + sky - shade) + fill * (1.0 - pigment), 0.0, 1.0);
}

// A curved moving reflection on the dark armor. Leave the face, saturated
// costume colors, brightest glints and black linework untouched.
vec3 bopArmorReflection(vec2 uv, vec3 paint, float phase) {
    float brightest = max(max(paint.r, paint.g), paint.b);
    float armor = smoothstep(0.025, 0.10, brightest) * (1.0 - smoothstep(0.26, 0.49, brightest));
    armor *= 1.0 - smoothstep(0.06, 0.19, abs(paint.r - paint.g));
    armor *= smoothstep(0.27, 0.46, uv.y);
    float dy = uv.y - 0.53;
    float d = abs(uv.x + dy * (dy + 0.63) - mix(-0.3, 1.6, phase));
    float band = 0.15 * (1.0 - smoothstep(0.0, 0.17, d));
    float glint = 0.22 * (1.0 - smoothstep(0.0, 0.026, d));
    return vec3(0.72, 0.78, 1.0) * armor * (band + glint);
}

// A high-resolution pose can shrink to a fraction of its texture size.
// Integrate coverage across the screen pixel so thin ink and blade edges
// do not pop in and out. Leave magnified art at its original sharpness.
vec4 bopInkTap(vec2 pos) {
    vec4 sampleColor = texture(tex, clamp(pos, bopCel.xy, bopCel.xy + bopCel.zw));
    return vec4(sampleColor.rgb * sampleColor.a, sampleColor.a);
}

vec4 bopInk(vec2 pos, vec2 footprint, vec2 size) {
    vec2 span = footprint * size;
    if (max(span.x, span.y) <= 1.3) return texture(tex, pos);
    vec2 offset = 0.25 * sqrt(max(span * span - 1.0, vec2(0.0))) / size;
    vec2 other = vec2(offset.x, -offset.y);
    vec4 ink = bopInkTap(pos + offset) + bopInkTap(pos - offset)
             + bopInkTap(pos + other) + bopInkTap(pos - other);
    return vec4(ink.rgb / max(ink.a, 0.0001), ink.a * 0.25);
}

// WebGL uploads browser-decoded images with straight alpha. Suppress
// faint matte noise, light the exposed edge and return premultiplied RGBA.
vec4 bopIllustration(vec2 uv) {
    vec2 pos = bopCel.xy + uv * bopCel.zw;
    vec2 footprint = fwidth(pos);
    // Sample along the light axis at roughly one screen pixel. Bound the
    // footprint at extreme zooms and keep both taps inside this drawing.
    vec2 size = vec2(textureSize(tex, 0));
    vec4 color = bopInk(pos, footprint, size);
    vec2 stepUV = clamp(footprint * size, vec2(1.0), vec2(3.0)) / size;
    vec2 direction = vec2(bopGrade.w, -1.0);
    vec2 edge = direction * stepUV;
    vec4 front = texture(tex, clamp(pos + edge, bopCel.xy, bopCel.xy + bopCel.zw));
    vec4 back = texture(tex, clamp(pos - edge, bopCel.xy, bopCel.xy + bopCel.zw));
    // Use opaque neighbors for paint detail. Transparent RGB must never
    // tint the face, blades or the tips of hair as the camera moves.
    vec3 delta = (color.rgb - front.rgb) * front.a;
    vec3 opposite = (color.rgb - back.rgb) * back.a;
    float detail = dot(delta + opposite, bopLuma);
    vec3 paint = color.rgb + clamp(detail * 0.16, -0.075, 0.075);
    float ridge = dot(delta - opposite, bopLuma);
    vec2 normal = direction * max(color.a - front.a, 0.0);
    float opacity = smoothstep(0.11, 0.96, color.a);
    vec3 rgb = bopShade(clamp(paint, 0.0, 1.0), uv.y, normal, ridge);
    if (bopGrade.x <= -2.0) {
        rgb += bopArmorReflection(uv, color.rgb, -bopGrade.x - 2.0);
    }
    return vec4(rgb * opacity, opacity);
}

// Reconstruct at actual output resolution, including fractional camera zoom.
// The outer ring estimates line continuity, silhouette and surface relief.
vec4 bopRemaster(vec2 uv) {
    vec2 extent = bopRegion.z > 0.0 ? bopRegion.zw : vec2(textureSize(tex, 0));
    vec2 pixel = uv * extent - 0.5;
    vec2 base = floor(pixel);
    vec2 f = fract(pixel);
    float width = clamp(0.192 + 0.38 * max(fwidth(pixel.x), fwidth(pixel.y)), 0.24, 0.48);
    vec4 a = bopSample(base, extent);
    vec4 b = bopSample(base + vec2(1, 0), extent);
    vec4 c = bopSample(base + vec2(0, 1), extent);
    vec4 d = bopSample(base + vec2(1), extent);
    if (a.a + b.a + c.a + d.a == 0.0) return vec4(0.0);
    vec4 west = bopSample(base + vec2(-1, 0), extent);
    vec4 west2 = bopSample(base + vec2(-1, 1), extent);
    vec4 east = bopSample(base + vec2(2, 0), extent);
    vec4 east2 = bopSample(base + vec2(2, 1), extent);
    vec4 north = bopSample(base + vec2(0, -1), extent);
    vec4 north2 = bopSample(base + vec2(1, -1), extent);
    vec4 south = bopSample(base + vec2(0, 2), extent);
    vec4 south2 = bopSample(base + vec2(1, 2), extent);
    vec4 surround = (west + west2 + east + east2 + north + north2 + south + south2) * 0.125;
    float context = bopDelta(surround, (b + c) * 0.5) - bopDelta(surround, (a + d) * 0.5);
    vec4 color = bopContour(a, b, c, d, f, width, context * 0.28);
    if (color.a < 0.001) return vec4(0.0);
    vec4 dx = bopBilinear(west - b, a - east, west2 - d, c - east2, f);
    vec4 dy = bopBilinear(north - c, north2 - d, a - south, b - south2, f);
    vec2 normal = vec2(dx.a, dy.a);
    float ridge = dot((dx.rgb * bopGrade.w - dy.rgb), bopLuma);
    // Reuse the existing contour taps to recover fine costume seams.
    vec3 paint = color.rgb / color.a;
    float detail = dot(paint * surround.a - surround.rgb, bopLuma);
    paint = clamp(paint + clamp(detail * 0.18, -0.08, 0.08), 0.0, 1.0);
    vec3 rgb = bopShade(paint, uv.y, normal, ridge);
    return vec4(isRgba ? rgb * color.a : rgb, color.a);
}
#endif
