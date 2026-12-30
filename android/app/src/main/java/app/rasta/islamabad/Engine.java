package app.rasta.islamabad;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.res.AssetManager;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import java.io.BufferedInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/** The routing engine (Python) and its server in this process. Started once; it outlives the screen. */
final class Engine {
    interface Listener { void changed(); }

    static volatile boolean ready;
    static volatile String problem;
    static volatile int percent = -1;              // of unpacking, after an installation or update
    static Listener listener;
    private static boolean started;
    private static final Handler main = new Handler(Looper.getMainLooper());

    private static native String begin(String app, String folder, String cache);
    private static native void again();

    static synchronized void start(Context any) {
        if (started) return;
        started = true;
        Context c = any.getApplicationContext();
        // Python needs more room than a thread gets by default
        new Thread(null, () -> {
            String wrong;
            try {
                File app = unpack(c), folder = new File(c.getFilesDir(), "Rasta"), cache = new File(c.getCacheDir(), "python");
                folder.mkdirs();
                System.loadLibrary("python3.14");
                System.loadLibrary("rasta");
                wrong = begin(app.getPath(), folder.getPath(), cache.getPath());
            } catch (Throwable e) {
                Log.e("Rasta", "start", e);
                wrong = e.getMessage() == null ? e.toString() : e.getMessage();
            }
            problem = wrong;
            ready = wrong == null;
            tell();
        }, "engine", 16 << 20).start();
    }

    /** Makes sure the server still answers. Not on the main thread. */
    static void serve() { if (ready) again(); }

    private static void tell() { main.post(() -> { if (listener != null) listener.changed(); }); }

    /** The engine needs real files: after an installation or update they are taken out of the app, once. */
    private static File unpack(Context c) throws Exception {
        File app = new File(c.getFilesDir(), "app");
        SharedPreferences kept = c.getSharedPreferences("app", Context.MODE_PRIVATE);
        long version = c.getPackageManager().getPackageInfo(c.getPackageName(), 0).lastUpdateTime;
        if (kept.getLong("unpacked", 0) == version) return app;
        kept.edit().remove("unpacked").commit();
        percent = 0;
        tell();
        delete(app);
        delete(new File(c.getCacheDir(), "python"));
        AssetManager assets = c.getAssets();
        List<String> files = new ArrayList<>();
        long all = 0, done = 0;
        for (String name : assets.list("data")) { files.add(name); try (android.content.res.AssetFileDescriptor f = assets.openFd("data/" + name)) { all += f.getLength(); } }
        long need = all + (120L << 20), free = c.getFilesDir().getUsableSpace();
        if (free < need) throw new IOException("The map needs " + (need >> 20) + " MB of free storage; this phone has " + (free >> 20) + " MB. Make some room, then open Rasta again.");
        byte[] b = new byte[1 << 20];
        File data = new File(app, "data");
        data.mkdirs();
        for (String name : files) try (InputStream in = assets.open("data/" + name); OutputStream out = new FileOutputStream(new File(data, name))) {
            for (int n; (n = in.read(b)) > 0; ) {
                out.write(b, 0, n);
                done += n;
                int p = (int) (done * 95 / all);
                if (p != percent) { percent = p; tell(); }
            }
        }
        List<String> has = java.util.Arrays.asList(assets.list(""));
        String own = null;
        for (String abi : android.os.Build.SUPPORTED_64_BIT_ABIS) if (own == null && has.contains("runtime-" + abi + ".zip")) own = "runtime-" + abi + ".zip";
        if (own == null) throw new IOException("Rasta needs a 64-bit phone.");
        for (String zip : new String[] {"runtime.zip", own})
            try (ZipInputStream in = new ZipInputStream(new BufferedInputStream(assets.open(zip), 1 << 16))) {
                for (ZipEntry e; (e = in.getNextEntry()) != null; ) {
                    File f = new File(app, e.getName());
                    if (!f.getCanonicalPath().startsWith(app.getCanonicalPath() + "/")) throw new IOException(e.getName());
                    f.getParentFile().mkdirs();
                    try (OutputStream out = new FileOutputStream(f)) { for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n); }
                }
            }
        kept.edit().putLong("unpacked", version).commit();
        percent = -1;
        return app;
    }

    private static void delete(File f) {
        File[] inside = f.listFiles();
        if (inside != null) for (File i : inside) delete(i);
        f.delete();
    }
}
