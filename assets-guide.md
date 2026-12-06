# Artwork and model integration

The code release contains no third-party binary assets. Browser network loading is optional and may be blocked. The asset studio (Settings → Import) accepts files for the current session. Permanent files can be uploaded using these paths:

```
assets/
  luffy-art.png
  zoro-art.png
  wano.jpg
  marineford.jpg
  sunny.jpg
  luffy/
    fighter.glb
    Idle.png
    Run.png
    Jump.png
    Fall.png
    Attack1.png
    Attack2.png
    Attack3.png
    Take Hit - white silhouette.png
    Death.png
  zoro/
    fighter.glb
    Idle.png
    Run.png
    Jump.png
    Fall.png
    Attack1.png
    Attack2.png
    Attack3.png
    Take hit.png
```

Sprite sequences are referenced from [One-Piece-FighterZ](https://github.com/aminester/One-Piece-FighterZ), a separate project; the code here is independently implemented. Sprite art is retro-resolution and some moves share clips. The exact frame counts are in `CLIPS` in `catalog.js`. Use transparent, equally sized horizontal frames; custom replacements should match the existing frame counts and alignment, or edit the catalog. Remote character portraits and stage URLs are in `catalog.js`. Stages are 2D backgrounds, not 3D replicas.

## 3D models
The optional renderer activates when both selected fighters have usable animated GLB models. It imports Three.js 0.170 from jsDelivr. Export skinned meshes with textures and embedded clips named `idle`, `run`, `jump`, `attack1`, `attack2`, `attack3`, `hurt`; optional `fall`, `guard`, `crouch`, `charge`, `death`. Models should face +Z and stand on the floor. Root-motion clips should be in-place. This release uses one GLB per fighter: transformations change combat stats but require new model/clip assets and code mapping for distinct visuals. Do not use unrigged OBJ or static GLBs. If GLBs or CDN access fail, the engine stays in sprite mode. Models are not supplied or verified in this release.

Possible sources to investigate (verify copyright permissions and animation availability independently): [rigged Luffy by Godfrey](https://sketchfab.com/3d-models/monkey-d-luffy-3e4a93a4043e4f9ca38295cfd0407c36), [Zoro model by BenAissa_Karim](https://sketchfab.com/3d-models/roronoa-zoro-eb444a21270549168546a10f5927c1ec). Neither has been tested here. A fan-model license alone may not cover underlying franchise IP. Use assets you have permission to publish.

## M.U.G.E.N assets
See [MUGEN.md](MUGEN.md) for AIR/SFF importing and compatibility limits.
