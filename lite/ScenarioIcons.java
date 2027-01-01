package lite;

import android.graphics.Bitmap;
import android.graphics.BitmapShader;
import android.graphics.Canvas;
import android.graphics.ImageDecoder;
import android.graphics.Paint;
import android.graphics.Shader;
import android.os.Handler;
import android.os.Looper;
import android.util.LruCache;
import android.widget.ImageView;
import com.android.volley.RequestQueue;
import com.android.volley.toolbox.BasicNetwork;
import com.android.volley.toolbox.HurlStack;
import com.android.volley.toolbox.ImageRequest;
import com.android.volley.toolbox.NoCache;
import java.io.File;
import java.io.IOException;
import java.lang.ref.WeakReference;
import java.util.WeakHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

public final class ScenarioIcons {
    private static final int LIMIT = 512;
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final ExecutorService FILES = Executors.newSingleThreadExecutor();
    private static final WeakHashMap<ImageView, ScenarioIcons> pending = new WeakHashMap<>();
    private static final LruCache<String, Bitmap> cache = new LruCache<String, Bitmap>(4 << 20) {
        @Override protected int sizeOf(String key, Bitmap value) {
            return value.getAllocationByteCount();
        }
    };
    private static RequestQueue queue;

    private final WeakReference<ImageView> target;
    private ImageRequest request;
    private Future<?> file;

    private ScenarioIcons(ImageView image) {
        target = new WeakReference<>(image);
        pending.put(image, this);
    }

    // Called for every bind, including empty paths and the game's own cache hits.
    public static void clear(ImageView image) {
        ScenarioIcons old = pending.remove(image);
        if (old != null) {
            if (old.request != null) old.request.cancel();
            if (old.file != null) old.file.cancel(false);
        }
        image.setImageDrawable(null);
    }

    public static void loadUrl(String url, ImageView image) {
        Bitmap hit = cache.get(url);
        if (hit != null) {
            image.setImageBitmap(hit);
            return;
        }
        if (queue == null) {
            queue = new RequestQueue(new NoCache(), new BasicNetwork(new HurlStack()), 2);
            queue.start();
        }
        ScenarioIcons job = new ScenarioIcons(image);
        job.request = new ImageRequest(url, bitmap -> job.finish(url, rounded(bitmap)),
                LIMIT, LIMIT, ImageView.ScaleType.CENTER_INSIDE, Bitmap.Config.ARGB_8888,
                error -> job.finish(url, null));
        job.request.setShouldCache(false);
        queue.add(job.request);
    }

    public static void loadFile(String path, ImageView image) {
        ScenarioIcons job = new ScenarioIcons(image);
        job.file = FILES.submit(() -> {
            Bitmap icon = read(path);
            MAIN.post(() -> job.finish(null, icon));
        });
    }

    private void finish(String url, Bitmap icon) {
        ImageView image = target.get();
        if (image == null || pending.get(image) != this) return;
        pending.remove(image);
        if (url != null && icon != null) cache.put(url, icon);
        image.setImageBitmap(icon);
    }

    private static Bitmap read(String path) {
        try {
            return rounded(ImageDecoder.decodeBitmap(ImageDecoder.createSource(new File(path)),
                    (decoder, info, source) -> {
                        decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
                        int size = Math.max(info.getSize().getWidth(), info.getSize().getHeight());
                        if (size > LIMIT) decoder.setTargetSampleSize(1 + (size - 1) / LIMIT);
                    }));
        } catch (IOException | SecurityException e) {
            return null;
        }
    }

    private static Bitmap rounded(Bitmap source) {
        int w = source.getWidth(), h = source.getHeight();
        Bitmap result = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        paint.setShader(new BitmapShader(source, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP));
        float radius = w / 8f;
        new Canvas(result).drawRoundRect(0, 0, w, h, radius, radius, paint);
        return result;
    }
}
