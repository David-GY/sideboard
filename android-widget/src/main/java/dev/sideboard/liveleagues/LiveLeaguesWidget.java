package dev.sideboard.liveleagues;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.view.View;
import android.widget.RemoteViews;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.time.Duration;
import java.time.Instant;
import java.time.OffsetDateTime;
import org.json.JSONArray;
import org.json.JSONObject;

/** Optional home-screen widget. Uses only the public live-league projection. */
public final class LiveLeaguesWidget extends AppWidgetProvider {
    private static final String REFRESH = "dev.sideboard.liveleagues.REFRESH";
    private static final String FEED = "https://raw.githubusercontent.com/David-GY/sideboard/refs/heads/feeds/leagues.json";
    private static final String FALLBACK = "https://sideboard-push.vercel.app/api/clock?action=widget";
    private static final String BOARD = "https://david-gy.github.io/sideboard/?page=leagues";
    private static final int[] ROWS = {R.id.live_row_1, R.id.live_row_2, R.id.live_row_3};

    @Override public void onUpdate(Context context, AppWidgetManager manager, int[] ids) {
        update(context, manager, ids);
    }

    @Override public void onReceive(Context context, Intent intent) {
        super.onReceive(context, intent);
        if (REFRESH.equals(intent.getAction())) {
            AppWidgetManager manager = AppWidgetManager.getInstance(context);
            update(context, manager, manager.getAppWidgetIds(new ComponentName(context, LiveLeaguesWidget.class)));
        }
    }

    private void update(Context context, AppWidgetManager manager, int[] ids) {
        if (ids.length == 0) return;
        PendingResult pending = goAsync();
        Context app = context.getApplicationContext();
        new Thread(() -> {
            try {
                JSONObject data;
                try { data = read(FEED); if (!fresh(data.optString("generatedAt"))) throw new IllegalStateException("Stale feed"); }
                catch (Exception first) { data = read(FALLBACK); }
                if (!fresh(data.optString("generatedAt"))) throw new IllegalStateException("Stale feed");
                for (int id : ids) manager.updateAppWidget(id, render(app, id, data));
            } catch (Exception error) {
                for (int id : ids) {
                    RemoteViews view = base(app, id);
                    view.setTextViewText(R.id.live_status, "Live status unavailable. Tap ↻ to retry.");
                    for (int row : ROWS) view.setViewVisibility(row, View.GONE);
                    manager.updateAppWidget(id, view);
                }
            } finally { pending.finish(); }
        }).start();
    }

    private static JSONObject read(String address) throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URL(address).openConnection();
        connection.setConnectTimeout(3500);
        connection.setReadTimeout(3500);
        connection.setUseCaches(false);
        try {
            if (connection.getResponseCode() != 200) throw new IllegalStateException("HTTP error");
            try (InputStream in = connection.getInputStream(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[8192];
                int n;
                while ((n = in.read(buffer)) != -1) {
                    if (out.size() + n > 2_000_000) throw new IllegalStateException("Feed too large");
                    out.write(buffer, 0, n);
                }
                return new JSONObject(out.toString("UTF-8"));
            }
        } finally { connection.disconnect(); }
    }

    private static boolean fresh(String value) {
        try {
            long age = Duration.between(OffsetDateTime.parse(value).toInstant(), Instant.now()).getSeconds();
            return age >= -60 && age <= 12 * 60;
        } catch (Exception ignored) { return false; }
    }

    private static RemoteViews base(Context context, int id) {
        RemoteViews view = new RemoteViews(context.getPackageName(), R.layout.live_leagues_widget);
        Intent refresh = new Intent(context, LiveLeaguesWidget.class).setAction(REFRESH);
        view.setOnClickPendingIntent(R.id.live_refresh, PendingIntent.getBroadcast(context, id, refresh,
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
        view.setOnClickPendingIntent(R.id.live_title, open(context, id * 10, BOARD));
        return view;
    }

    private static PendingIntent open(Context context, int id, String url) {
        Uri uri = Uri.parse(url);
        if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null) uri = Uri.parse(BOARD);
        Intent intent = new Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        return PendingIntent.getActivity(context, id, intent, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static RemoteViews render(Context context, int id, JSONObject data) throws Exception {
        RemoteViews view = base(context, id);
        JSONArray groups = data.getJSONArray("liveLeagues");
        int count = 0, shown = 0;
        for (int i = 0; i < groups.length(); i++) {
            JSONObject group = groups.getJSONObject(i);
            JSONArray events = group.getJSONArray("events");
            JSONObject first = null;
            for (int j = 0; j < events.length(); j++) {
                JSONObject event = events.getJSONObject(j);
                if (fresh(event.optString("observed"))) { count++; if (first == null) first = event; }
            }
            if (first != null && shown < ROWS.length) {
                int row = ROWS[shown];
                view.setTextViewText(row, group.optString("label") + " · " + first.optString("title"));
                view.setViewVisibility(row, View.VISIBLE);
                view.setOnClickPendingIntent(row, open(context, id * 10 + shown + 1, first.optString("url")));
                shown++;
            }
        }
        for (int i = shown; i < ROWS.length; i++) view.setViewVisibility(ROWS[i], View.GONE);
        view.setTextViewText(R.id.live_status, count == 0 ? "No confirmed live events" : count + " live events");
        return view;
    }
}
