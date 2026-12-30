# Jellyfin transcoding: practical options

## What we have tested

Our checks, not online benchmarks: LinuxServer Jellyfin 12.4 runs on Talos
Kubernetes with an Intel GPU exposed as `gpu.intel.com/i915`. QSV and VPP
were confirmed; an FFmpeg log showed a VAAPI tone-mapping filter and
`h264_qsv` output tagged BT.709. Intel OpenCL initialization failed because
no platform was found. VPP defaults were 16/1; the remote TV is currently
smooth at 15.

One 1080p HDR10-to-SDR live run reached 2.27x realtime; a more recent
3832x1600-to-SDR Mac playback run reached 0.857x at about 6 Mbps. These are
different workloads, not comparable benchmark runs. Below 1x sustained
encoding speed can eventually cause buffering; a smooth TV session does not
establish headroom for other content or concurrent streams.

## Recommended approach

Prefer direct play when the client, network and media permit it. Jellyfin
lists direct play, remux and audio-only direct stream as lower-load options
than video transcoding; client capabilities and bitrate constraints affect
the server's choice ([Jellyfin transcoding documentation](https://jellyfin.org/docs/general/post-install/transcoding/)).
Avoid changing a working TV setup solely to chase a benchmark.

For incompatible content, retain hardware transcoding and evaluate the
result on the actual display. Jellyfin recommends QSV for mainstream Intel
GPUs on Linux, with VA-API for older supported GPUs; it documents GPU and
tone-mapping compatibility and verification steps in its
[Intel guide](https://jellyfin.org/docs/general/post-install/transcoding/hardware-acceleration/intel/).
QSV working does not imply OpenCL works. VPP is the observed path here;
investigate OpenCL separately only if a needed feature requires it. Do not
assume a tone-mapping option always improves color.

## Alternatives to live video transcoding

- **Keep a compatible copy:** selectively prepare an SDR, client-compatible
  version of problem titles while keeping the HDR original. Jellyfin
  [supports multiple movie versions](https://jellyfin.org/docs/general/server/media/movies/#multiple-versions):
  each filename starts with the exact movie-folder name, followed by a
  separator and version label. Select the intended version in the client.
  Test color, subtitles, audio and playback before relying on the copy;
  SDR conversion does not preserve HDR.
- **Scripts or automation:** yes, offline FFmpeg scripts and conditional
  library processors are options, not a requirement for Jellyfin. For
  example, [Tdarr's documentation](https://docs.tdarr.io/docs/welcome/what/)
  describes rule-based processing using FFmpeg or HandBrake. Treat its
  rules as a separate workflow to evaluate, not a proven improvement for
  this setup.
- Start with one representative title and a separate output, preserving the
  original. Check storage and quality, and schedule any offline work away
  from playback. Avoid mass conversion: it consumes space and compute, and
  may lose metadata, tracks, or quality.

## Small playback test

1. Play a representative HDR title on the target client. In Jellyfin's
   dashboard note whether playback is direct play, remux, direct stream or
   video transcode, and why the client requested conversion.
2. Inspect that session's FFmpeg transcode log: record input resolution,
   codec and HDR format, output codec and color tags, hardware decoder,
   filters, encoder, errors and sustained `speed=` after startup. Verify the
   actual path rather than assuming a dashboard setting means every stage
   uses hardware.
3. Watch several minutes including a seek, compare color and smoothness, and
   repeat for the difficult Mac workload. Change only one setting at a time.
   If sustained speed is below 1x or playback buffers, try a compatible
   client or an offline copy before increasing concurrent load.
4. If multiple streams are expected, test them together during a safe
   window. A single-stream result is not a concurrency capacity estimate;
   offline encoding competes for the same limited resources.
