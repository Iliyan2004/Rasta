package app.rasta.islamabad;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.os.Bundle;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import java.util.Locale;

/** Speaks over music and podcasts, turning them down for as long as it takes. */
final class Voice {
    private final TextToSpeech speaker;
    private final AudioManager sound;
    private final AudioFocusRequest quiet;
    private boolean ready;
    private volatile int number;

    Voice(Context c, Runnable whenReady) {
        AudioAttributes guidance = new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build();
        sound = c.getSystemService(AudioManager.class);
        quiet = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(guidance).build();
        TextToSpeech[] made = new TextToSpeech[1];
        android.os.Handler main = new android.os.Handler(android.os.Looper.getMainLooper());
        made[0] = new TextToSpeech(c.getApplicationContext(), status -> main.post(() -> {
            ready = status == TextToSpeech.SUCCESS;
            if (ready) {
                made[0].setAudioAttributes(guidance);
                made[0].setOnUtteranceProgressListener(new UtteranceProgressListener() {
                    @Override public void onStart(String id) {}
                    @Override public void onDone(String id) { rest(id); }
                    @Override public void onError(String id) { rest(id); }
                });
            }
            whenReady.run();
        }));
        speaker = made[0];
    }

    private void rest(String id) { if (id.equals("" + number)) sound.abandonAudioFocusRequest(quiet); }

    boolean has(String language) {
        try { return ready && speaker.isLanguageAvailable(new Locale(language)) >= TextToSpeech.LANG_AVAILABLE; } catch (Exception e) { return false; }
    }

    void say(String text, String lang) {
        if (!ready) return;
        speaker.setLanguage(Locale.forLanguageTag(lang));
        sound.requestAudioFocus(quiet);
        String id = "" + ++number;
        if (speaker.speak(text, TextToSpeech.QUEUE_FLUSH, new Bundle(), id) != TextToSpeech.SUCCESS) rest(id);
    }

    void close() { speaker.shutdown(); sound.abandonAudioFocusRequest(quiet); }
}
