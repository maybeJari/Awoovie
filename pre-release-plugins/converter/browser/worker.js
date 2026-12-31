// Converts an original in the browser of the viewer. The picture stays as it is, only the sound is made new when
// the browser can't play it. page.js puts mediabunny.js and the decoder for the sound in front of this.
const { AudioSampleSink, AudioSampleSource, EncodedAudioPacketSource, EncodedPacketSink } = Mediabunny,
  { EncodedVideoPacketSource, Input, Mp4OutputFormat, NullTarget, Output, UrlSource } = Mediabunny;
globalThis.MediabunnyAc3?.registerAc3Decoder();
globalThis.MediabunnyDts?.registerDtsDecoder();
globalThis.MediabunnyTrueHd?.registerTrueHdDecoder();

const SOUNDS = [
  ['aac', 'mp4a.40.2'],
  ['opus', 'opus'],
];
const STEREO = { numberOfChannels: 2, sampleRate: 48000 };
let picture, sound, keep, codec, run;

async function open({ url, track }) {
  const source = new UrlSource(url, { requestInit: { credentials: 'include' } });
  const input = new Input({ source, formats: Mediabunny.ALL_FORMATS });
  picture = await input.getPrimaryVideoTrack();
  sound = (await input.getAudioTracks())[track];
  const about = { video: await picture.getCodecParameterString() };
  about.duration =
    (await input.getDurationFromMetadata([picture])) || (await input.computeDuration([picture]));
  if (sound) {
    about.audio = await sound.getCodecParameterString();
    about.sounds = [];
    if (await sound.canDecode())
      for (const [name, type] of SOUNDS)
        if (await Mediabunny.canEncodeAudio(name, { ...STEREO, bitrate: 192000 }))
          about.sounds.push([name, type]);
  }
  return about;
}
// what the page chose: the sound as it is, or one of the others
function choose(chosen) {
  keep = chosen.keep;
  codec = chosen.codec;
}

// goes through the file from one place on, and gives pieces of a video that MediaSource can play
class Run {
  constructor(at) {
    this.asked = at;
    this.end = -1;
    this.pieces = [];
  }
  async start() {
    const parts = this.pieces,
      add = (data) => parts.push(data.slice());
    this.output = new Output({
      target: new NullTarget(),
      format: new Mp4OutputFormat({
        fastStart: 'fragmented',
        minimumFragmentDuration: 1,
        onFtyp: add,
        onMoov: add,
        onMoof: add,
        onMdat: (data) => {
          add(data);
          this.whole = true;
        },
      }),
    });
    const frames = new EncodedPacketSink(picture);
    const first = (await frames.getKeyPacket(this.asked)) || (await frames.getFirstKeyPacket());
    this.frames = frames.packets(first);
    this.toPicture = new EncodedVideoPacketSource(await picture.getCodec());
    this.output.addVideoTrack(this.toPicture);
    this.config = { decoderConfig: await picture.getDecoderConfig() };
    if (sound) {
      const from = Math.max(0, first.timestamp);
      if (keep) {
        const packets = new EncodedPacketSink(sound);
        this.sounds = packets.packets((await packets.getPacket(from)) || (await packets.getFirstPacket()));
        this.toSound = new EncodedAudioPacketSource(await sound.getCodec());
        this.soundConfig = { decoderConfig: await sound.getDecoderConfig() };
      } else {
        this.sounds = new AudioSampleSink(sound).samples(from);
        this.toSound = new AudioSampleSource({ codec, bitrate: 192000, transform: STEREO });
      }
      this.output.addAudioTrack(this.toSound);
    }
    this.heard = sound ? -1 : Infinity;
    await this.output.start();
  }
  async listen(until) {
    // the sound goes a little ahead of the picture
    while (this.heard < until) {
      const { value, done } = await this.sounds.next();
      if (done) {
        this.heard = Infinity;
        this.toSound.close();
        return;
      }
      this.heard = value.timestamp + value.duration;
      // some start before zero, that can't be written
      if (value.timestamp >= 0) await this.toSound.add(value, this.soundConfig);
      value.close?.();
    }
  }
  async next() {
    this.whole = false;
    while (!this.whole && !this.done) {
      const { value, done } = await this.frames.next();
      if (done) {
        await this.listen(Infinity);
        await this.output.finalize();
        this.done = true;
        break;
      }
      this.end = Math.max(this.end, value.timestamp + value.duration);
      await this.listen(value.timestamp + 0.5);
      await this.toPicture.add(value, this.config);
    }
    if (!this.pieces.length) return null;
    return new Blob(this.pieces.splice(0)).arrayBuffer();
  }
  goesOn(at) {
    // whether the player wants what comes next, or skipped to another place
    if (this.end <= this.asked) return Math.abs(at - this.asked) < 0.5;
    return Math.abs(at - this.end) < 2.5;
  }
  close() {
    this.frames?.return();
    this.sounds?.return();
    this.output?.cancel().catch(() => {});
  }
}
async function read(at) {
  if (!run?.goesOn(at)) {
    run?.close();
    run = new Run(at);
    await run.start();
  }
  return run.next();
}

// one after the other, in the order they come in
let before = Promise.resolve();
onmessage = ({ data: [id, name, value] }) => {
  before = before.then(async () => {
    try {
      const answer = await { open, choose, read }[name](value);
      postMessage([id, answer], answer instanceof ArrayBuffer ? [answer] : []);
    } catch (error) {
      postMessage([id, null, String(error?.message || error)]);
    }
  });
};
