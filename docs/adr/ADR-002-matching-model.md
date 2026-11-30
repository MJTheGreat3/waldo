# ADR-002: DINOv2-small in ONNX for image embeddings

> Since 2026-12-01 the matcher serves the int8 export of this model (`dinov2-small-int8` 1.1.0), promoted through the canary in ADR-011: same scores, about half the time per image. Everything below still holds for it; the fp32 export stays in the image for a rollback.

- Status: accepted
- Date: 2026-11-30

## Context

Matching needs a vector for every listing photo, so that a lost item's photos can be compared with found items' photos (SRS 7.1 to 7.5). The SRS asks for a pretrained model rather than one trained here, CPU-only inference that fits the laptop, under 5 seconds per image after warm-up (NFR-003), weights pinned and documented, kept in their own image layer, and model name, version and preprocessing visible (FR-029).

The task is instance matching: is this the same umbrella, not just another umbrella. Two photos of one object differ in angle, distance, light and camera.

## Decision

The matcher serves **DINOv2 ViT-S/14** (`facebook/dinov2-small`, Apache-2.0) as the fp32 ONNX export from `onnx-community/dinov2-small` at revision `8b1f705a`, run with onnxruntime on the CPU.

- **Embedding:** the CLS token of the last hidden state, 384 numbers, L2-normalised, so a dot product is the cosine similarity. pgvector stores and compares these.
- **Preprocessing,** the model's own: correct the EXIF orientation, convert to RGB (transparency becomes white), resize the shortest edge to 256 with bicubic sampling, centre-crop 224, scale to 0..1, normalise with the ImageNet mean and std.
- **Packaging:** the Dockerfile fetches the file at the pinned revision with `ADD --checksum`, in a `FROM scratch` stage, and copies it into its own layer under `/models/dinov2-small` with `model/manifest.json`. A code change reuses that 88 MB layer. At startup the matcher checks the file's sha256 against the manifest again and stays not ready if it differs.
- **Version:** the manifest is the one source of the model's name and version (`dinov2-small` 1.0.0). `/model-info`, `/embed` responses and the inference metrics carry it, and stored embeddings will record it, so a model change can tell old vectors from new. The old `MODEL_VERSION` setting is gone.
- **Serving:** one inference at a time on one thread, which matches the pod's one-core limit. `/embed` takes the raw image body, `/similarity` takes two images. Inputs are limited to JPEG, PNG and WebP, 12 MB and 40 megapixels, and refused before decoding when over.

Measured in the runtime image with 1 CPU and 512 MiB: 0.45 s to load, about 150 ms per `/embed` call, about 200 MiB resident.

On real photos from scikit-image's samples, two views of the same motorcycle scored 0.98, and crops, darkening, a 20° tilt and a low-quality copy scored 0.86 to 1.00. Unrelated photos (a cat, coffee, a rocket, an astronaut) scored 0.13 or less against each other. The mean of the patch tokens separated slightly worse than the CLS token. The unit tests check the same behaviour on CC0 and public-domain images. The labelled set of real lost and found pairs, the thresholds and the CI gate on them come later (ADR-007).

## Alternatives considered

- **CLIP ViT-B/32** (MIT). Learns what a picture is about, from captions, so two different black backpacks look alike to it, which is the wrong error for lost and found. Its image model is 352 MB in fp32.
- **An ImageNet classifier's features** (ResNet-50, MobileNetV3). Small and fast, but trained to name classes, so instances of one class collapse together. Self-supervised DINOv2 features are known to work better for retrieval.
- **DINOv2 int8 (24 MB).** A quarter of the size, but quantisation changes the scores, and fp32 already meets the time and memory budgets. It can be tried against the labelled set later.
- **Larger DINOv2 (base, 86M parameters).** Better features at about four times the cost per image. Not needed until the labelled set shows small is not good enough.
- **Downloading the weights when the pod starts.** Needs network access and a cache on every start, and the image would no longer say which weights it serves.

## Consequences

- The matcher image grows to about 620 MB: 88 MB of weights and about 180 MB of Python packages, mostly onnxruntime and numpy.
- The build fetches the weights from Hugging Face once; after that the layer is cached. If Hugging Face changes the file at that revision, the checksum fails the build rather than shipping different weights.
- The centre crop drops the edges of a non-square photo. An item at the edge of the frame can be missed; the upload guidance should say to fill the frame.
- Changing the model or its preprocessing makes stored embeddings incomparable with new ones. Every stored embedding records the model version, and a new version needs re-embedding before matches use it.
