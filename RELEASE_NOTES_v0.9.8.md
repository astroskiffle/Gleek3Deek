# Gleek3Deek v0.9.8

(In progress. Entries are added here as each change is made.)

## Fixed

- **Black paint and dark steel get a visible sun highlight in the shaded "PBR materials" view.** The shader added the sun's highlight to display values, so the 4% a black surface reflects showed as barely anything, where the path tracer and F3D show a clear soft highlight. For a surface that reflects little (its reflectivity below about 0.15, fading out by 0.45) the highlight is now added in linear light, as a real display shows it. Bright metals keep the plain sum and look as before.
