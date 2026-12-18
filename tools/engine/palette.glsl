#ifdef GL_ES
uniform bool bopSmooth;

// Resolve each palette index separately. Mixing the indices would introduce
// unrelated costume colours and fetches across tile boundaries cause halos.
vec4 bopSample(vec2 pixel) {
    vec2 safePixel = clamp(pixel, vec2(0.0), bopRegion.zw - 1.0);
    float index = texelFetch(tex, ivec2(bopRegion.xy + safePixel), 0).r;
    vec4 color = texture(pal, vec2(index * 0.9966, 0.5));
    if (mask == -1) color.a = 1.0;
    return vec4(color.rgb * color.a, color.a);
}

vec4 bopResolve(vec2 uv) {
    vec2 pixel = uv * bopRegion.zw - 0.5;
    vec2 base = floor(pixel);
    vec2 blend = smoothstep(vec2(0.08), vec2(0.92), fract(pixel));
    vec4 upper = mix(bopSample(base), bopSample(base + vec2(1, 0)), blend.x);
    vec4 lower = mix(bopSample(base + vec2(0, 1)), bopSample(base + vec2(1)), blend.x);
    vec4 color = mix(upper, lower, blend.y);
    return vec4(color.rgb / max(color.a, 0.001), color.a);
}
#endif
