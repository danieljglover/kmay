package uk.kmay.media;

import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.os.SystemClock;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import org.json.*;
import java.util.*;

/** Visible, cancellable comparison. The server owns the deadline, the ranking and the 1080p minimum;
 *  this screen groups sources by outcome and smooths the server's ETA so it counts down steadily. */
final class ComparisonScreen {
    /** Active phases, most immediate first: In progress lists speed tests, then checks, then link searches, then waiting sources. */
    static final List<String> ACTIVE=Arrays.asList("testing","validating","resolving","waiting"),FAILED=Arrays.asList("unavailable","timed_out","cancelled");
    final MainActivity a;
    final int generation;
    final String base, token;
    final TextView status, explanation, activity;
    final ProgressBar progress;
    final LinearLayout actions, rows;
    final Button finish, cancelButton;
    final Map<String,Row> cache=new HashMap<>();
    String id="";
    boolean stopped=false, finishing=false, polling=true;
    double eta=-1;long tick;int filled,polls;

    ComparisonScreen(MainActivity a) {
        this.a=a;generation=a.generation;
        base=a.prefs.getString("proxyUrl","");token=a.prefs.getString("proxyToken","");
        JSONObject m=a.selected;
        // A short header keeps the source list above the fold; its rows take no focus, so a remote cannot scroll to them.
        FrameLayout header=new FrameLayout(a);a.body.addView(header,new LinearLayout.LayoutParams(-1,-2));a.browser.backdrop(header,m,166);
        LinearLayout copy=a.column();copy.setPadding(a.dp(32),0,a.dp(30),a.dp(8));header.addView(copy,new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM));
        copy.addView(a.browser.eyebrow(m.optString("type").equals("series")?"SERIES":"FILM"));
        TextView name=a.text(m.optString("name"),30,MainActivity.INK);name.setTypeface(Typeface.create("sans-serif-condensed",Typeface.BOLD));name.setLetterSpacing(-.01f);name.setSingleLine();name.setEllipsize(TextUtils.TruncateAt.END);copy.addView(name);
        if(!a.videoLabel.isEmpty()&&!a.videoLabel.equals(m.optString("name")))copy.addView(a.text(a.videoLabel,13,TvStyle.META));
        status=a.text(EnglishAudio.SEARCH,18,MainActivity.INK);status.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));status.setPadding(0,a.dp(4),0,a.dp(2));a.body.addView(status);a.sourceStatus=status;
        explanation=a.text("Each source gets up to 20 s of testing. The best verified English source at 1080p or above plays automatically.",13,MainActivity.MUTED);a.body.addView(explanation);
        progress=new ProgressBar(a,null,android.R.attr.progressBarStyleHorizontal);a.style.meter(progress);
        LinearLayout.LayoutParams bar=new LinearLayout.LayoutParams(-1,a.dp(6));bar.setMargins(0,a.dp(14),0,a.dp(8));a.body.addView(progress,bar);
        activity=a.text("Contacting your media server…",14,TvStyle.META);a.body.addView(activity);
        actions=a.row();actions.setPadding(0,a.dp(10),0,a.dp(2));a.body.addView(actions);
        finish=a.button("Play best so far",this::finish);a.style.button(finish,true);finish.setEnabled(false);actions.addView(finish);
        cancelButton=a.button("Cancel",()->{cancel();a.details(a.selected);});actions.addView(cancelButton);cancelButton.post(cancelButton::requestFocus);
        rows=a.column();a.body.addView(rows);
    }

    void start() {
        // The proxy then buffer-tests its top streams from where playback will start before it completes.
        try { request("/v1/comparisons",ProxyClient.title(a).put("buffer_test",true).put("start_seconds",a.prefs.getLong("position:"+a.videoId,0)/1000.0)); }
        catch(Exception e){fail(Net.message(e));}
    }
    boolean current(){return !stopped&&generation==a.generation&&!a.isFinishing();}
    void request(String path,JSONObject payload){
        a.jobs.execute(()->{try{
            if(path.equals("/v1/comparisons"))EnglishAudio.requireProxy(ProxyClient.request(base,token,"/v1/status",null));
            JSONObject result=ProxyClient.request(base,token,path,payload);
            a.runOnUiThread(()->{
                if(!current()){cancelRemote(result.optString("id",id));return;}
                id=result.optString("id",id);render(result);
            });
        }catch(Exception e){a.runOnUiThread(()->{if(current())fail(Net.message(e));});}});
    }
    void render(JSONObject result){
        boolean done=result.optString("state").equals("complete"),buffering=!done&&result.optString("phase").equals("buffering");
        // The buffer test runs after the comparison's own budget, so the deadline includes its time.
        double elapsed=result.optDouble("elapsed_seconds",0),budget=result.optDouble("budget_seconds",60)+result.optDouble("buffer_budget_seconds",0);int testBudget=result.optInt("test_budget_seconds",20);
        // Older proxies send no ETA; the time left in the budget is then only an upper bound.
        boolean estimated=result.has("eta_seconds");
        double left=done?0:smooth(Math.min(budget-elapsed,estimated?result.optDouble("eta_seconds"):budget-elapsed));
        filled=Math.max(filled,done?1000:(int)(1000*elapsed/Math.max(.1,elapsed+left)));progress.setProgress(filled);
        List<JSONObject> tests=Net.objects(result.optJSONArray("buffer"));
        if(!done)status.setText(buffering?"Checking the best sources for buffering":finishing?"Finishing comparison…":EnglishAudio.SEARCH);
        explanation.setText(buffering?"Each is downloaded from where you'll start, the way the player would. Video must arrive at least "+String.format(Locale.UK,"%.1f",result.optDouble("buffer_pass",1.5))+"× faster than it plays."
            :"Each source gets up to "+testBudget+" s of testing. The best verified English source at 1080p or above plays automatically.");
        List<Row> passed=new ArrayList<>(),active=new ArrayList<>(),failed=new ArrayList<>(),buffered=new ArrayList<>();List<String> queued=new ArrayList<>();int total=0;
        for(int i=0;i<tests.size();i++){
            if(tests.get(i).optString("state").equals("skipped"))continue;
            Row row=cache.get("buffer#"+i);if(row==null){row=new Row();cache.put("buffer#"+i,row);}
            row.buffer(tests.get(i),result.optDouble("buffer_window_seconds",20));buffered.add(row);
        }
        for(JSONObject p:Net.objects(result.optJSONArray("providers"))){
            String phase=p.optString("state"),key=p.optString("id",p.optString("name")+"#"+total);total++;
            if(phase.equals("queued")){queued.add(p.optString("name"));continue;}
            Row row=cache.get(key);if(row==null){row=new Row();cache.put(key,row);}
            row.show(p,testBudget);(phase.equals("ready")?passed:FAILED.contains(phase)?failed:active).add(row);
        }
        // Passed sources in the order they would win (older proxies send no rank, so their order stays).
        Collections.sort(passed,(x,y)->Integer.compare(x.rank,y.rank));
        Collections.sort(active,(x,y)->ACTIVE.indexOf(x.phase)-ACTIVE.indexOf(y.phase));
        int checked=passed.size()+failed.size();
        rows.removeAllViews();group("Buffer test",buffered,3);group("Passed",passed,5);group("In progress",active,4);
        if(!queued.isEmpty()){
            rows.addView(heading("Queued"));
            TextView line=names(TextUtils.join(", ",queued.subList(0,Math.min(4,queued.size())))+(queued.size()>4?"  +"+(queued.size()-4):""));
            line.setCompoundDrawables(a.style.icon("Clock",MainActivity.MUTED),null,null,null);line.setCompoundDrawablePadding(a.dp(14));rows.addView(line);
        }
        group("Not usable",failed,3);
        int testing=0;for(int i=0;i<tests.size();i++)if(tests.get(i).optString("state").equals("testing"))testing=i+1;
        activity.setText(total==0?"Contacting your media server…":buffering?remaining(left,estimated)+"  ·  buffer test "+Math.max(1,testing)+" of "+tests.size()
            :remaining(left,estimated)+"  ·  "+checked+" of "+total+" checked  ·  "+passed.size()+" passed");
        JSONObject best=result.optJSONObject("best");
        finish.setText(best==null?"Play best so far":"Play best so far  ·  "+quality(best));
        finish.setEnabled(!finishing&&!buffering&&result.optInt("working")>0&&!done);
        if(done){
            stopped=true;a.comparison=null;
            activity.setText(checked+" of "+total+" sources checked in "+Math.round(elapsed)+" s");
            a.resolved.clear();a.streamKeys.clear();
            for(JSONObject stream:EnglishAudio.streams(result.optJSONArray("streams")))a.addStream(stream,stream.optString("provider_id"));
            if(a.resolved.isEmpty()){
                explanation.setText("The comparison has finished. Playback has not started.");
                List<JSONObject> fallback=EnglishAudio.streams(result.optJSONArray("fallback"));
                if(fallback.isEmpty()){status.setText(EnglishAudio.NONE);ending();return;}
                // Below 1080p is never autoplayed; offer it, and let playback fall back within these streams only.
                JSONObject lower=fallback.get(0);String size=lower.optString("resolution");
                status.setText("No 1080p source found");
                activity.setText("Best available: "+lower.optString("provider_name",lower.optString("name"))+"  ·  "+quality(lower));
                Button play=a.button("Play best available ("+(size.isEmpty()?"lower quality":size)+")",()->{a.resolved.clear();a.streamKeys.clear();for(JSONObject s:fallback)a.addStream(s,s.optString("provider_id"));if(!a.resolved.isEmpty())a.play(a.resolved.get(0));});
                a.style.button(play,true);play.setCompoundDrawables(a.style.icon("Play",MainActivity.INK),null,null,null);play.setCompoundDrawablePadding(a.dp(10));ending(play);return;
            }
            JSONObject chosen=a.resolved.get(0),fastest=null,smooth=null;
            for(JSONObject t:tests){if(t.optString("state").equals("passed"))smooth=t;if(t.optString("state").equals("failed")&&(fastest==null||t.optDouble("realtime")>fastest.optDouble("realtime")))fastest=t;}
            if(result.optString("buffer_verdict").equals("failed")){
                // Every tested stream fell behind playback: say so rather than start one that keeps stopping.
                status.setText("The best sources keep buffering");
                explanation.setText("None kept ahead of playback in the buffer test. Playback has not started.");
                if(fastest!=null)activity.setText("Fastest tested: "+fastest.optString("provider_name")+"  ·  video arrives at "+String.format(Locale.UK,"%.1f",fastest.optDouble("realtime"))+"× playing speed");
                Button play=a.button("Play anyway",()->a.play(a.resolved.get(0)));a.style.button(play,true);play.setCompoundDrawables(a.style.icon("Play",MainActivity.INK),null,null,null);play.setCompoundDrawablePadding(a.dp(10));
                ending(play);return;
            }
            status.setText("Playing "+chosen.optString("provider_name",chosen.optString("name"))+"  ·  "+quality(chosen));
            explanation.setText(smooth!=null?"It passed the buffer test: video arrives "+String.format(Locale.UK,"%.1f",smooth.optDouble("realtime"))+"× faster than it plays. Playback starts automatically."
                :"The best tested source has been selected. Playback starts automatically.");
            finish.setVisibility(View.GONE);cancelButton.setText("Back to details");
            a.autoStarted=true;
            a.handler.postDelayed(()->{if(generation==a.generation)a.play(chosen);},900);
        }else if(polling){
            // One chain of polls: a response from before Finish was pressed can't start a second one.
            int ticket=++polls;a.handler.postDelayed(()->{if(ticket==polls&&current())request("/v1/comparisons/"+id,null);},500);
        }
    }
    static String bufferText(JSONObject e){
        switch(e.optString("state")){
            case "waiting":return "Waiting";
            case "testing":return "Downloading the way the player would";
            case "passed":return "Smooth: video arrives "+String.format(Locale.UK,"%.1f",e.optDouble("realtime"))+"× faster than it plays";
            case "untested":return "This stream type can't be buffer-tested";
            default:String reason=e.optString("reason");return reason.isEmpty()?"Buffers":reason;
        }
    }
    /** Counts down between polls, follows a lower estimate at once, and moves only part of the way towards a higher one. */
    double smooth(double target){
        long now=SystemClock.elapsedRealtime();
        if(eta>=0){double counted=Math.max(0,eta-(now-tick)/1000.0);if(target>counted)target=counted+(target-counted)*.3;}
        eta=Math.max(0,target);tick=now;return eta;
    }
    /** Nearest 5 s above 20 s, whole seconds below. Without a server estimate the figure is an upper bound. */
    static String remaining(double seconds,boolean estimated){
        if(seconds<3)return "Almost done";
        long shown=seconds>20?Math.round(seconds/5)*5:Math.round(seconds);
        return (estimated?"About ":"Up to ")+shown+" s left";
    }
    static String quality(JSONObject s){
        String size=s.optString("resolution"),speed=mbps(s.optDouble("sample_mbps",0));
        return size.isEmpty()?speed:size+"  ·  "+speed;
    }
    /** Whole Mbps, with one decimal below 10 so a slow pass never reads as "0 Mbps". */
    static String mbps(double value){return String.format(Locale.UK,value<10?"%.1f Mbps":"%.0f Mbps",value);}
    static String describe(JSONObject p){
        int total=p.optInt("streams_total"),tested=p.optInt("tested"),working=p.optInt("working");
        switch(p.optString("state")){
            case "resolving":return "Finding video links";
            case "validating":return "Checking for English dialogue";
            case "testing":return "Testing speed";
            case "waiting":return total>0?"Waiting for its turn  ·  "+tested+" of "+total+" tested":"Waiting for its turn";
            case "ready":return working>1?working+" working links":"Passed";
            case "timed_out":return "Out of time";
            case "cancelled":return "Cancelled";
            default:String reason=p.optString("reason");return !reason.isEmpty()?reason:tested==0?"No video links":"No working video";
        }
    }
    TextView heading(String title){TextView t=a.text(title.toUpperCase(Locale.UK),10,MainActivity.MUTED);a.style.label(t);t.setPadding(0,a.dp(14),0,a.dp(6));return t;}
    /** One muted line of source names, for queued sources and the rest of a long group. */
    TextView names(String text){TextView line=a.text(text,13,MainActivity.MUTED);line.setSingleLine();line.setEllipsize(TextUtils.TruncateAt.END);line.setGravity(Gravity.CENTER_VERTICAL);line.setPadding(a.dp(15),a.dp(2),0,a.dp(2));return line;}
    void group(String title,List<Row> list,int limit){
        if(list.isEmpty())return;
        rows.addView(heading(title));
        for(Row row:list.subList(0,Math.min(limit,list.size()))){LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.setMargins(0,0,0,a.dp(4));rows.addView(row.view,lp);}
        if(list.size()<=limit)return;
        List<String> rest=new ArrayList<>();for(Row row:list.subList(limit,list.size()))rest.add(row.name.getText().toString());
        rows.addView(names("+"+rest.size()+" more  ·  "+TextUtils.join(", ",rest.subList(0,Math.min(4,rest.size())))+(rest.size()>4?"…":"")));
    }
    /** Finished without playback: these choices replace Play best so far and Cancel. */
    void ending(Button... first){
        actions.removeAllViews();for(Button b:first)actions.addView(b);
        actions.addView(a.button("Retry comparison",()->a.sources(true)));actions.addView(a.button("Choose source manually",()->a.sources(false)));
        View focus=actions.getChildAt(0);focus.post(focus::requestFocus);
    }
    void finish(){if(id.isEmpty()||finishing)return;finishing=true;finish.setEnabled(false);status.setText("Finishing comparison…");request("/v1/comparisons/"+id+"/finish",new JSONObject());}
    void fail(String message){cancel();finish.setEnabled(false);status.setText("Comparison unavailable");explanation.setText(message);activity.setText("Playback has not started.");ending();}
    void cancelRemote(String key){if(key.isEmpty()||a.jobs.isShutdown())return;a.jobs.execute(()->{try{ProxyClient.request(base,token,"/v1/comparisons/"+key+"/cancel",new JSONObject());}catch(Exception ignored){}});}
    void cancel(){if(stopped)return;stopped=true;cancelRemote(id);if(a.comparison==this)a.comparison=null;}

    /** One source: a status icon or spinner, its name, what is happening, then picture size and speed, or a test meter. */
    final class Row {
        final LinearLayout view=a.row();
        final ImageView icon=new ImageView(a);
        final ProgressBar spinner=new ProgressBar(a),meter=new ProgressBar(a,null,android.R.attr.progressBarStyleHorizontal);
        final TextView name=a.text("",14,MainActivity.INK),detail=a.text("",13,MainActivity.MUTED),size=a.text("",11,MainActivity.INK),speed=a.text("",13,TvStyle.META);
        String phase="",look="";int rank=Integer.MAX_VALUE;
        Row(){
            view.setPadding(a.dp(14),a.dp(5),a.dp(16),a.dp(5));view.setMinimumHeight(a.dp(38));view.setBackground(a.style.surface(TvStyle.SURFACE,0,TvStyle.RADIUS));
            FrameLayout mark=new FrameLayout(a);mark.addView(icon,new FrameLayout.LayoutParams(a.dp(18),a.dp(18),Gravity.CENTER));
            spinner.setIndeterminateTintList(ColorStateList.valueOf(MainActivity.INK));mark.addView(spinner,new FrameLayout.LayoutParams(a.dp(16),a.dp(16),Gravity.CENTER));view.addView(mark,new LinearLayout.LayoutParams(a.dp(22),a.dp(22)));
            name.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));name.setSingleLine();name.setEllipsize(TextUtils.TruncateAt.END);name.setPadding(a.dp(12),0,a.dp(12),0);view.addView(name,new LinearLayout.LayoutParams(a.dp(210),-2));
            detail.setSingleLine();detail.setEllipsize(TextUtils.TruncateAt.END);view.addView(detail,new LinearLayout.LayoutParams(0,-2,1));
            a.style.meter(meter);LinearLayout.LayoutParams mp=new LinearLayout.LayoutParams(a.dp(96),a.dp(4));mp.setMargins(a.dp(12),0,a.dp(4),0);view.addView(meter,mp);
            size.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));size.setBackground(a.style.surface(TvStyle.RAISED,0,TvStyle.RADIUS));size.setPadding(a.dp(8),a.dp(3),a.dp(8),a.dp(3));
            LinearLayout.LayoutParams sp=new LinearLayout.LayoutParams(-2,-2);sp.setMargins(a.dp(12),0,0,0);view.addView(size,sp);
            speed.setGravity(Gravity.END);view.addView(speed,new LinearLayout.LayoutParams(a.dp(76),-2));
        }
        void show(JSONObject p,int testBudget){
            String now=p.optString("state");boolean failed=FAILED.contains(now);
            phase=now;rank=p.optInt("rank",Integer.MAX_VALUE);
            // A passing stream shows its picture size and speed, also while the source tests its other links.
            boolean result=p.has("best_mbps")&&!failed;
            paint(ACTIVE.contains(now)?null:failed?"Cross":"Check",failed,p.optString("name"),describe(p),
                now.equals("validating")||now.equals("testing")?p.optDouble("test_seconds",0)/Math.max(1,testBudget):-1,
                result?p.optString("best_resolution"):"",result?mbps(p.optDouble("best_mbps")):"");
        }
        /** One stream in the buffer test, with how much faster than playback its video arrived. */
        void buffer(JSONObject e,double window){
            String state=e.optString("state");boolean failed=state.equals("failed")||state.equals("untested"),measured=state.equals("passed")||state.equals("failed");
            paint(state.equals("testing")?null:state.equals("waiting")?"Clock":failed?"Cross":"Check",failed,e.optString("provider_name"),bufferText(e),
                state.equals("testing")?e.optDouble("seconds",0)/Math.max(1,window):-1,e.optString("resolution"),
                measured?String.format(Locale.UK,"%.1f×",e.optDouble("realtime")):"");
        }
        /** A null glyph shows the spinner; a negative fraction hides the test meter. */
        void paint(String glyph,boolean dim,String title,String text,double fraction,String resolution,String right){
            name.setText(title);detail.setText(text);
            String state=glyph==null?"spinner":glyph+dim;
            if(!state.equals(look)){
                look=state;spinner.setVisibility(glyph==null?View.VISIBLE:View.GONE);icon.setVisibility(glyph==null?View.GONE:View.VISIBLE);
                if(glyph!=null)icon.setImageDrawable(a.style.icon(glyph,dim?MainActivity.MUTED:MainActivity.INK));
                view.setAlpha(dim?.55f:1);
            }
            meter.setVisibility(fraction<0?View.GONE:View.VISIBLE);if(fraction>=0)meter.setProgress((int)(1000*Math.min(1,fraction)));
            size.setText(resolution);size.setVisibility(resolution.isEmpty()?View.GONE:View.VISIBLE);
            speed.setText(right);
        }
    }
}
