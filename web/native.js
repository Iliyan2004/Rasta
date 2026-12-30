// The page's side of the iPhone app (the other side is App/Bridge.swift): location, voice, sharing, reminders and the screen.
// In an ordinary browser, used only for testing, the browser's own location and voice take over.
'use strict';
const MAPS = `http://${location.hostname}:${+location.port + 1}/api/`;      // the pieces of the map come from an address of their own (engine/server.py)
const Native = (() => {
  const port = window.webkit && webkit.messageHandlers && webkit.messageHandlers.rasta;
  const phone = window.RASTA || {};                 // set by the app before the page loads: {urdu, hindi: is that voice installed?}
  const tell = (what, data) => port && port.postMessage(Object.assign({what}, data));
  let onFix = null, onProof = null;

  // Where the iPhone has no Urdu voice: the guidance phrases are the same words in Hindi, so the Hindi voice reads them, respelled.
  const HI = {'دائیں': 'दाएँ', 'بائیں': 'बाएँ', 'مڑیں': 'मुड़ें', 'یو': 'यू', 'ٹرن': 'टर्न', 'لیں': 'लें', 'سیدھا': 'सीधा', 'چلتے': 'चलते', 'رہیں': 'रहें', 'روانہ': 'रवाना', 'ہوں': 'हों',
    'آپ': 'आप', 'اپنی': 'अपनी', 'منزل': 'मंज़िल', 'پر': 'पर', 'پہنچ': 'पहुँच', 'گئے': 'गए', 'ہیں': 'हैं', 'ہے': 'है', 'کے': 'के', 'کا': 'का', 'سے': 'से', 'میں': 'में', 'ہی': 'ही', 'نہ': 'न', 'نہیں': 'नहीं', 'پاس': 'पास', 'طرف': 'तरफ़',
    'پہلے': 'पहले', 'دوسرے': 'दूसरे', 'تیسرے': 'तीसरे', 'چوتھے': 'चौथे', 'پانچویں': 'पाँचवें', 'چھٹے': 'छठे', 'گول': 'गोल', 'چکر': 'चक्कर', 'راستے': 'रास्ते', 'راستہ': 'रास्ता', 'دوسرا': 'दूसरा', 'نکلیں': 'निकलें',
    'میٹر': 'मीटर', 'کلومیٹر': 'किलोमीटर', 'بعد': 'बाद', 'قریب': 'क़रीब', 'ترین': 'तरीन', 'سڑک': 'सड़क', 'آگے': 'आगे', 'بند': 'बंद', 'موجود': 'मौजूद', 'اسپیڈ': 'स्पीड', 'کیمرہ': 'कैमरा', 'انڈر': 'अंडर', 'جائیں': 'जाएँ',
    'تیز': 'तेज़', 'مل': 'मिल', 'گیا': 'गया', 'حادثہ': 'हादसा', 'خطرہ': 'ख़तरा', 'کام': 'काम', 'فلائی': 'फ़्लाई', 'اوور': 'ओवर', 'چڑھیں': 'चढ़ें', 'نیا': 'नया', 'نیچے': 'नीचे', 'پارکنگ': 'पार्किंग', 'وقت': 'वक़्त',
    'ختم': 'ख़त्म', 'ہونے': 'होने', 'والا': 'वाला', 'پانی': 'पानी', 'پولیس': 'पुलिस', 'چیک': 'चेक', 'پوسٹ': 'पोस्ट'};
  const hindi = t => t.replace(/،/g, ',').replace(/۔/g, '.').replace(/[\u0600-\u06ff]+/g, w => HI[w] || w);
  // what to say, and in which voice: {text, lang}
  function voice(text, lang) {
    if (lang !== 'ur') return {text, lang: 'en-GB'};
    return port && !phone.urdu && phone.hindi ? {text: hindi(text), lang: 'hi-IN'} : {text, lang: 'ur-PK'};
  }
  return {
    phone: !!port, hindi, voice, tell,
    // position: cb({lat, lon, heading, speed (m/s), accuracy (m)}); heading and speed are null when unknown
    watch(cb) {
      onFix = cb;
      if (port) return tell('locate');
      navigator.geolocation && navigator.geolocation.watchPosition(p => cb({lat: p.coords.latitude, lon: p.coords.longitude, heading: p.coords.heading, speed: p.coords.speed, accuracy: p.coords.accuracy}), () => {}, {enableHighAccuracy: true, maximumAge: 1000});
    },
    fix(p) { if (onFix) onFix(p); },                // called by the app
    speak(text, lang) {
      const v = voice(text, lang); if (port) return tell('speak', v);
      if (!('speechSynthesis' in window)) return;
      const u = new SpeechSynthesisUtterance(v.text); u.lang = v.lang; speechSynthesis.cancel(); speechSynthesis.speak(u);
    },
    share(text, url) { port ? tell('share', {text, url}) : navigator.share && navigator.share({text, url}).catch(() => {}); },
    // Google's sign-in sheet: gives Google's signed note, or fails with "cancelled", "refused", …
    login(client) { return new Promise((ok, no) => { if (!port) return no(Error('only in the app')); onProof = r => r.proof ? ok(r.proof) : no(Error(r.error)); tell('login', {client}); }); },
    signed(r) { const f = onProof; onProof = null; if (f) f(r); },          // called by the app
    remind(at, text) { tell('remind', {at, text}); },          // at: unix seconds; null text takes the reminder back
    // the drive: keeps the screen on and location running, and lets the app speak the turns itself while another app is in front
    drive(route) { tell('drive', {route}); },
    theme(dark) { tell('theme', {dark}); },
  };
})();
