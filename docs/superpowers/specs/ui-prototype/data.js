// Made-up measurements of a made-up PC. Loudness is in dB above the quiet room.
const SPEEDS = Array.from({ length: 17 }, (_, i) => 20 + 5 * i);

const FANS = [
  {
    id: 'cpu', name: 'CPU cooler', percent: 38, rpm: 690,
    level: [1.6, 2.4, 3.6, 5.1, 6.8, 8.2, 9.7, 11.0, 12.4, 13.6, 14.9, 16.1, 17.2, 18.4, 19.5, 20.6, 21.7],
    hiddenTo: 25, hums: [],
    title: 'CPU cooler does not hum',
    say: 'Every speed is fine.',
    todo: ['Nothing to change.'],
    notes: [],
  },
  {
    id: 'rear', name: 'Rear exhaust', percent: 42, rpm: 610,
    level: [0.9, 1.2, 1.9, 2.8, 4.2, 12.6, 15.4, 13.1, 8.9, 10.2, 11.6, 12.9, 14.1, 15.3, 16.4, 17.5, 18.5],
    hiddenTo: 35, hums: [[45, 55]],
    title: 'Rear exhaust hums at 45 to 55 %',
    say: 'Keep it at 40 % or below, or at 60 % or above.',
    todo: [
      'Open FanControl and choose the curve of Rear exhaust.',
      'Put a point at 40 % and the next one at 60 %, one degree apart, so the fan jumps over the hum.',
      'Save, then listen while the PC warms up.',
    ],
    notes: [
      ['The hum is a tone at 113 Hz at 50 %.', 'It is 11 dB louder than the speeds around it lead you to expect, and was there again when that speed was repeated.'],
      ['A tone at 1,920 Hz was heard once, at 80 %.', 'It may be something else in the room, so it does not count.'],
    ],
  },
  {
    id: 'front', name: 'Front intake', percent: 35, rpm: 540,
    level: [1.1, 1.5, 2.1, 2.9, 4.4, 6.0, 7.5, 8.9, 10.3, 11.6, 12.8, 14.0, 15.1, 16.2, 17.3, 18.3, 19.3],
    hiddenTo: 35, hums: [], pulsing: [40, 100],
    title: 'Front intake pulses from 40 % up',
    say: 'Two fans at almost the same speed swell and fade together.',
    todo: [
      'Move one of its two fans to System Fan #3, which looks unused. Then you can run them at different speeds.',
      'Check first that nothing is plugged in there, and that your motherboard manual allows a fan on it.',
      'Run the sound test again afterwards.',
    ],
    notes: [
      ['The room hides this fan up to 35 %.', 'It is at most as loud as shown there, so a very quiet hum could be missed.'],
    ],
  },
  {
    id: 'top', name: 'Top exhaust', percent: 40, rpm: 650,
    level: [1.0, 1.4, 2.2, 3.3, 4.9, 6.6, 8.0, 9.4, 10.7, 12.0, 13.3, 14.4, 15.6, 16.7, 17.7, 18.8, 19.8],
    hiddenTo: 30, hums: [],
    title: 'Top exhaust does not hum',
    say: 'Every speed is fine.',
    todo: ['Nothing to change.'], notes: [],
  },
];

// Real ones first. Virtual inputs are other programs' processed sound.
const MICS = [
  { id: 'cam', name: 'HD Webcam', kind: 'webcam' },
  { id: 'usb', name: 'USB Headset', kind: 'headset' },
  { id: 'line', name: 'USB Audio Device', kind: null },
  { id: 'v1', name: 'Mixer Out 1', virtual: true },
  { id: 'v2', name: 'Mixer Out 2', virtual: true },
  { id: 'v3', name: 'Noise Remover', virtual: true },
];

// [id, name, where to put it]
const KINDS = [
  ['webcam', 'Webcam', 'Leave it where it is, and do not move it during the test.'],
  ['headset', 'Headset', 'Take it off and lay it next to the PC, microphone towards the case.'],
  ['bluetooth', 'Bluetooth headset', 'These often remove fan noise. Use a webcam or a cabled microphone if you have one.'],
  ['builtin', 'Built into the laptop or monitor', 'Keep the laptop or monitor where it is during the test.'],
  ['desk', 'Microphone on the desk', 'Point it at the PC, and do not move it during the test.'],
  ['measurement', 'Measurement microphone', 'Put it on a stand near the PC, out of the breeze of the fans.'],
  ['unknown', 'Not sure', 'Put it near the PC if you can, and do not move it during the test.'],
];

const PLANS = {
  quiet: { name: 'Quietest', noise: '6 dB quieter', heat: '4.1 °C warmer', cpu: '81 °C', shift: -9 },
  balanced: { name: 'Balanced', noise: '4 dB quieter', heat: '1.6 °C warmer', cpu: '78 °C', shift: 0, pick: true },
  cool: { name: 'Coolest', noise: '1 dB quieter', heat: '0.8 °C cooler', cpu: '76 °C', shift: 10 },
};
