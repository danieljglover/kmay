package uk.kmay.media;

import android.app.AlertDialog;
import android.graphics.Typeface;
import android.text.*;
import android.text.style.ForegroundColorSpan;
import android.view.*;
import android.widget.*;
import androidx.recyclerview.widget.*;
import com.bumptech.glide.Glide;
import com.bumptech.glide.load.model.GlideUrl;
import com.bumptech.glide.load.model.LazyHeaders;
import org.json.*;
import java.text.SimpleDateFormat;
import java.util.*;
import java.util.concurrent.Future;

/** Live TV: a Sky-style guide over the proxy's line-up. Owns its navigation, preferences and playback
 *  independently of the VOD library. Rows can stand for several equivalent channels (members). */
final class LiveScreen {
    final MainActivity a;
    String tab="TV guide",view=LiveGrid.ALL,sport="",mode="today",country="",etag="",focused="";
    final LiveGrid.Cache cache=new LiveGrid.Cache();
    List<LiveGrid.Row> rows=new ArrayList<>(),shown=new ArrayList<>();
    final List<JSONObject> items=new ArrayList<>(),countries=new ArrayList<>();
    JSONArray genres=new JSONArray();
    LiveGuide guide;RecyclerView list;TextView status,loading,channelLine,titleLine,metaLine,description;ProgressBar progress;FrameLayout preview;ImageView art;LinearLayout chips,content;
    Future<?> request;android.os.CancellationSignal cancellation;int requestId=0,fetchId=0,fetching=0;
    final ArrayDeque<Object[]> queue=new ArrayDeque<>();final Set<String> pending=new HashSet<>();final List<android.os.CancellationSignal> fetches=new ArrayList<>();
    LinearLayout savedRoot,savedBody,savedNav;View savedFocus,dockedRoot;
    final LiveBanner banner;
    JSONObject playing;String playingKind="channel",currentStream="";
    final Set<String> excluded=new LinkedHashSet<>();
    boolean retried=false,foreground=true,searching=false;
    AlertDialog reminderDialog;long lastLineup=0;
    final Runnable info=this::info,need=this::fetchNeeded;
    List<LiveGrid.Row> needRows=new ArrayList<>();long needFrom,needTo;
    final Runnable reminders=new Runnable(){public void run(){if(foreground){long now=System.currentTimeMillis()/1000;checkReminders(now);if(a.page.equals("live")&&guide!=null){guide.invalidate();info();if(now-lastLineup>=600)background();}}a.handler.postDelayed(this,15000);}};
    LiveScreen(MainActivity a){this.a=a;banner=new LiveBanner(a,this);a.handler.post(reminders);}
    interface Result {void accept(JSONObject value) throws Exception;}
    interface Failure {void accept(String message);}
    void call(String path,JSONObject payload,Result result){call(path,payload,result,this::error);}
    void call(String path,JSONObject payload,Result result,Failure failure){
        int id=++requestId,g=a.generation;
        if(request!=null)request.cancel(true);
        if(cancellation!=null)cancellation.cancel();
        android.os.CancellationSignal signal=new android.os.CancellationSignal();cancellation=signal;
        request=a.jobs.submit(()->{try{
            JSONObject value=ProxyClient.request(a.prefs.getString("proxyUrl",""),a.prefs.getString("proxyToken",""),path,payload,signal);
            a.runOnUiThread(()->{if(id!=requestId||g!=a.generation)return;try{result.accept(value);}catch(Exception e){failure.accept(Net.message(e));}});
        }catch(Exception e){a.runOnUiThread(()->{if(id==requestId&&g==a.generation)failure.accept(Net.message(e));});}});
    }
    void error(String message){if(status!=null)status.setText(message+"  Select Retry in ⋯ to try again.");}
    String enc(String value){try{return java.net.URLEncoder.encode(value,"UTF-8");}catch(Exception e){return "";}}
    JSONObject json(String... values){JSONObject j=new JSONObject();try{for(int i=0;i<values.length;i+=2)j.put(values[i],values[i+1]);}catch(Exception ignored){}return j;}
    String clock(long seconds){return seconds<=0?"Time unconfirmed":new SimpleDateFormat("EEE HH:mm",Locale.getDefault()).format(new Date(seconds*1000));}
    String shortClock(long seconds){return new SimpleDateFormat("HH:mm",Locale.getDefault()).format(new Date(seconds*1000));}
    static long now(){return System.currentTimeMillis()/1000;}
    Set<String> saved(String key){return new LinkedHashSet<>(a.prefs.getStringSet("live:"+key,Collections.emptySet()));}
    void toggle(String key,String id){Set<String> values=saved(key);if(!values.remove(id))values.add(id);a.prefs.edit().putStringSet("live:"+key,values).apply();}
    List<String> list(String key){List<String> out=new ArrayList<>();JSONArray values=a.arrayPref(key);for(int i=0;i<values.length();i++)out.add(values.optString(i));return out;}
    GlideUrl proxied(String path){return new GlideUrl(a.prefs.getString("proxyUrl","")+path,new LazyHeaders.Builder().addHeader("Authorization","Bearer "+a.prefs.getString("proxyToken","")).build());}
    Button chip(LinearLayout row,String label,boolean selected,Runnable action){Button b=a.button(label,action);a.style.button(b,selected);b.setTextSize(12);b.setPadding(a.dp(14),0,a.dp(14),0);LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-2,a.dp(34));lp.setMargins(0,a.dp(2),a.dp(8),a.dp(2));row.addView(b,lp);return b;}

    void show(){
        // With a docked preview the guide is rebuilt under the player instead of replacing it.
        PlayerScreen docked=a.playback!=null&&a.playback.docked?a.playback:null;
        cancel();list=null;guide=null;searching=false;if(docked!=null)a.browser.build("live");else a.shell("live");
        // The guide fills the height, so the body leaves the shell's ScrollView.
        ViewGroup oldParent=(ViewGroup)a.body.getParent();oldParent.removeView(a.body);
        a.root.removeViewAt(1);a.root.addView(a.body,new LinearLayout.LayoutParams(0,-1,1));
        a.body.setPadding(a.dp(22),a.dp(14),a.dp(22),a.dp(8));
        country=a.prefs.getString("live:country","");view=a.prefs.getString("live:view",LiveGrid.ALL);
        LinearLayout bar=a.row();a.body.addView(bar,new LinearLayout.LayoutParams(-1,a.dp(42)));
        for(String title:new String[]{"TV guide","On now","Sports"})chip(bar,title,tab.equals(title),()->{tab=title;show();});
        bar.addView(new View(a),new LinearLayout.LayoutParams(0,1,1));
        chip(bar,countryName()+"  ▾",false,()->LiveSources.countries(this));
        chip(bar,"Search",false,this::search);
        chip(bar,"⋯",false,this::more).setContentDescription("More Live TV options");
        // Info panel: focused programme on the left, artwork (or the docked player) on the right.
        LinearLayout panel=a.row();panel.setGravity(Gravity.TOP);panel.setPadding(0,a.dp(8),0,a.dp(6));a.body.addView(panel,new LinearLayout.LayoutParams(-1,a.dp(124)));
        LinearLayout text=a.column();panel.addView(text,new LinearLayout.LayoutParams(0,-1,1));
        channelLine=a.text("",12,TvStyle.SECONDARY);channelLine.setMaxLines(1);text.addView(channelLine);
        titleLine=a.text("",21,MainActivity.INK);titleLine.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));titleLine.setMaxLines(1);titleLine.setEllipsize(TextUtils.TruncateAt.END);text.addView(titleLine);
        metaLine=a.text("",12,TvStyle.META);metaLine.setMaxLines(1);metaLine.setEllipsize(TextUtils.TruncateAt.END);text.addView(metaLine);
        description=a.text("",12,TvStyle.SECONDARY);description.setMaxLines(2);description.setEllipsize(TextUtils.TruncateAt.END);description.setLineSpacing(a.dp(2),1);text.addView(description);
        progress=new ProgressBar(a,null,android.R.attr.progressBarStyleHorizontal);progress.setMax(1000);progress.setProgressTintList(android.content.res.ColorStateList.valueOf(TvStyle.ACCENT));progress.setVisibility(View.INVISIBLE);text.addView(progress,new LinearLayout.LayoutParams(a.dp(260),a.dp(4)));
        status=a.text("Connecting to your TV server…",11,TvStyle.SECONDARY);status.setMaxLines(1);status.setEllipsize(TextUtils.TruncateAt.END);text.addView(status);
        preview=new FrameLayout(a);preview.setBackground(a.style.surface(TvStyle.SURFACE,0,TvStyle.RADIUS));preview.setClipToOutline(true);
        art=new ImageView(a);art.setScaleType(ImageView.ScaleType.CENTER_CROP);preview.addView(art,new FrameLayout.LayoutParams(-1,-1));
        LinearLayout.LayoutParams plp=new LinearLayout.LayoutParams(a.dp(196),a.dp(110));plp.leftMargin=a.dp(16);panel.addView(preview,plp);
        preview.setOnClickListener(v->fullScreen());
        chips=a.browser.controls(a.body);
        content=a.column();a.body.addView(content,new LinearLayout.LayoutParams(-1,0,1));
        if(docked!=null)attach(docked);
        if(!a.prefs.getBoolean("proxyEnabled",false)){status.setText("Live TV requires your media proxy. Configure and enable it in Manage sources.");titleLine.setText("Live TV");content.addView(a.button("Configure server",a.browser::sourceSettings));return;}
        if(tab.equals("Sports")){sports();return;}
        call("/v1/live/capabilities",null,value->{JSONObject features=value.optJSONObject("features");if(value.optInt("version")!=1||features==null||features.optInt("lineup")<1){status.setText("Update your media proxy to version 1.6 for the TV guide.");return;}lineup(true);});
    }
    String countryName(){for(JSONObject c:countries)if(c.optString("code").equals(country.isEmpty()?"uk":country))return c.optString("name");return country.isEmpty()||country.equals("uk")?"United Kingdom":country.toUpperCase(Locale.ROOT);}

    /** The whole country's line-up; filters run locally so chips switch instantly. */
    void lineup(boolean build){
        status.setText("Loading channels…");
        call("/v1/live/lineup?country="+enc(country)+"&etag="+(build&&!rows.isEmpty()?enc(etag):""),null,value->{
            lastLineup=now();
            if(!value.optBoolean("unchanged")){rows=LiveGrid.rows(value.optJSONArray("rows"));etag=value.optString("etag");genres=value.optJSONArray("genres");countries.clear();countries.addAll(Net.objects(value.optJSONArray("countries")));country=value.optString("country",country);}
            content();
        });
    }
    /** Ten-minute line-up check that never cancels what the viewer is doing. */
    void background(){
        lastLineup=now();int g=fetchId;String path="/v1/live/lineup?country="+enc(country)+"&etag="+enc(etag);
        a.jobs.execute(()->{try{JSONObject value=ProxyClient.request(a.prefs.getString("proxyUrl",""),a.prefs.getString("proxyToken",""),path,null);
            a.runOnUiThread(()->{if(g!=fetchId||value.optBoolean("unchanged")||guide==null&&list==null)return;rows=LiveGrid.rows(value.optJSONArray("rows"));etag=value.optString("etag");genres=value.optJSONArray("genres");filter();});}catch(Exception ignored){}});
    }
    List<LiveGrid.Row> filtered(){return LiveGrid.filter(rows,view,saved("favourites"),saved("hidden"),list("live:recentOrder"),list("live:order"),a.prefs.getBoolean("live:allListings",false));}
    void content(){
        content.removeAllViews();chips();shown=filtered();
        if(tab.equals("On now")){onNow();return;}
        guide=new LiveGuide(a,cache,new LiveGuide.Listener(){
            public void focus(LiveGrid.Row row,LiveGrid.Cell cell){focused=row.id;a.handler.removeCallbacks(info);a.handler.postDelayed(info,100);}
            public void select(LiveGrid.Row row,LiveGrid.Cell cell,boolean watch){
                boolean now=watch||cell==null||cell.programme==null||cell.airing(now());
                if(now&&a.playback!=null&&a.playback.docked&&playing!=null&&row.is(playing.optString("id"))){fullScreen();return;}
                if(watch||cell==null||cell.programme==null||cell.airing(now()))tune(row.json,"channel",false);else programme(row,cell.programme);}
            public void menu(LiveGrid.Row row,LiveGrid.Cell cell){channelMenu(row,cell==null?null:cell.programme);}
            public void need(List<LiveGrid.Row> rows,long from,long to){LiveScreen.this.need(rows,from,to);}
        });
        guide.reminders=reminderKeys();guide.playing=playing==null?"":playing.optString("id");
        content.addView(guide,new LinearLayout.LayoutParams(-1,-1));
        guide.setRows(shown,focused);summary();
        LiveGuide created=guide;created.post(()->{if(created==guide)created.requestFocus();});
    }
    void filter(){shown=filtered();chips();if(guide!=null){guide.setRows(shown,focused);guide.reminders=reminderKeys();}if(list!=null&&list.getAdapter()!=null)list.getAdapter().notifyDataSetChanged();summary();}
    void summary(){int hiddenListings=0;if(!a.prefs.getBoolean("live:allListings",false))for(LiveGrid.Row r:rows)if(!r.listed)hiddenListings++;
        status.setText(shown.size()+" channels"+(hiddenListings>0&&!view.equals(LiveGrid.FAVOURITES)?" · "+hiddenListings+" without listings hidden":"")+" · Hold Select for options");if(shown.isEmpty()){titleLine.setText(view);metaLine.setText("");description.setText("Nothing here yet. Choose another category, or add favourites from a channel's options.");}}
    void chips(){
        chips.removeAllViews();Map<String,Integer> counts=LiveGrid.genreCounts(rows,saved("hidden"),a.prefs.getBoolean("live:allListings",false));
        List<String> names=new ArrayList<>(Arrays.asList(LiveGrid.ALL,LiveGrid.FAVOURITES,LiveGrid.RECENT));
        for(int i=0;genres!=null&&i<genres.length();i++)names.add(genres.optJSONObject(i).optString("name"));
        if(view.equals(LiveGrid.HIDDEN))names.add(LiveGrid.HIDDEN);
        for(String name:names){Integer n=counts.get(name);if(n==null&&!name.equals(LiveGrid.FAVOURITES)&&!name.equals(LiveGrid.RECENT)&&!name.equals(LiveGrid.HIDDEN)&&!name.equals(LiveGrid.ALL))continue;
            chip(chips,name+(n==null?"":"  "+n),view.equals(name),()->{view=name;a.prefs.edit().putString("live:view",name).apply();filter();View chip=chips.findViewWithTag(name);if(chip!=null)chip.requestFocus();}).setTag(name);}
    }

    /** Info panel for the focused cell, with artwork after a short pause so held keys stay smooth. */
    void info(){
        if(guide==null||titleLine==null||guide.rows.isEmpty())return;
        LiveGrid.Row row=guide.current();LiveGrid.Cell cell=guide.cell();long now=now();
        channelLine.setText(row.label()+"  ·  "+row.genre);
        JSONObject p=cell==null?null:cell.programme;
        titleLine.setText(cell==null?row.name:cell.title());
        if(p==null){metaLine.setText(cell!=null&&cell.loading?"Loading listings…":"This channel has not published a schedule for this time.");description.setText("Select to watch "+row.name+".");progress.setVisibility(View.INVISIBLE);}
        else{metaLine.setText(meta(p,now));description.setText(p.optString("description"));
            boolean airing=cell.airing(now);progress.setVisibility(airing?View.VISIBLE:View.INVISIBLE);if(airing)progress.setProgress((int)((now-cell.start)*1000/Math.max(1,cell.end-cell.start)));}
        a.handler.removeCallbacks(artwork);a.handler.postDelayed(artwork,250);
    }
    final Runnable artwork=this::artwork;
    void artwork(){
        if(guide==null||art==null||guide.rows.isEmpty())return;LiveGrid.Row row=guide.current();LiveGrid.Cell cell=guide.cell();String path=cell==null||cell.programme==null?"":cell.programme.optString("art");
        if(!path.isEmpty()){art.setScaleType(ImageView.ScaleType.CENTER_CROP);Glide.with(a).load(proxied(path)).error(Glide.with(a).load(row.logo.isEmpty()?null:proxied(row.logo)).fitCenter()).into(art);}
        else if(!row.logo.isEmpty()){art.setScaleType(ImageView.ScaleType.FIT_CENTER);art.setPadding(a.dp(36),a.dp(24),a.dp(36),a.dp(24));Glide.with(a).load(proxied(row.logo)).into(art);return;}
        else Glide.with(a).clear(art);
        art.setPadding(0,0,0,0);
    }
    String meta(JSONObject p,long now){
        List<String> parts=new ArrayList<>();long start=p.optLong("start"),end=p.optLong("end");
        for(String key:new String[]{"episode","subtitle"})if(!p.optString(key).isEmpty())parts.add(p.optString(key));
        SimpleDateFormat day=new SimpleDateFormat("yyyyMMdd",Locale.getDefault());boolean today=day.format(new Date(start*1000)).equals(day.format(new Date(now*1000)));
        parts.add(start<=now&&now<end?"On now until "+shortClock(end):(today?"":new SimpleDateFormat("EEE",Locale.getDefault()).format(new Date(start*1000))+" ")+shortClock(start)+"-"+shortClock(end));
        parts.add((end-start)/60+" min");
        JSONArray categories=p.optJSONArray("categories");String category=categories!=null&&categories.length()>0?categories.optString(0):p.optString("category");if(!category.isEmpty())parts.add(category);
        if(p.optInt("year")>0)parts.add(String.valueOf(p.optInt("year")));
        if(p.optBoolean("new"))parts.add("NEW");
        if(start>now&&reminderKeys().contains(focused+":"+start))parts.add("Reminder set");
        return String.join("  ·  ",parts);
    }

    /** Programmes for visible rows, in six-hour blocks: at most two requests at once, separate from call(). */
    void need(List<LiveGrid.Row> rows,long from,long to){needRows=rows;needFrom=from;needTo=to;a.handler.removeCallbacks(need);a.handler.postDelayed(need,150);}
    void fetchNeeded(){
        long now=now();Map<Long,List<String>> blocks=new TreeMap<>();
        for(LiveGrid.Row r:needRows)for(long b:cache.missing(r.id,Math.min(needFrom,LiveGrid.floor(now)),needTo,now))if(!pending.contains(r.id+":"+b))blocks.computeIfAbsent(b,k->new ArrayList<>()).add(r.id);
        for(Map.Entry<Long,List<String>> e:blocks.entrySet()){List<String> ids=e.getValue();for(int i=0;i<ids.size();i+=100){List<String> batch=new ArrayList<>(ids.subList(i,Math.min(ids.size(),i+100)));for(String id:batch)pending.add(id+":"+e.getKey());queue.add(new Object[]{e.getKey(),batch});}}
        drain();
    }
    @SuppressWarnings("unchecked")
    void drain(){
        while(fetching<2&&!queue.isEmpty()){
            Object[] next=queue.poll();long block=(Long)next[0];List<String> ids=(List<String>)next[1];int g=fetchId;fetching++;
            android.os.CancellationSignal signal=new android.os.CancellationSignal();fetches.add(signal);
            String path="/v1/live/guide?ids="+enc(String.join(",",ids))+"&start="+block+"&end="+(block+LiveGrid.Cache.BLOCK);
            a.jobs.execute(()->{JSONObject value=null;try{value=ProxyClient.request(a.prefs.getString("proxyUrl",""),a.prefs.getString("proxyToken",""),path,null,signal);}catch(Exception ignored){}
                JSONObject result=value;a.runOnUiThread(()->{fetches.remove(signal);if(g!=fetchId)return;fetching--;for(String id:ids)pending.remove(id+":"+block);
                    if(result!=null){JSONObject programmes=result.optJSONObject("programmes");long now=now();for(String id:ids)cache.put(id,block,programmes==null?null:programmes.optJSONArray(id),now);
                        if(guide!=null){guide.invalidate();info();}banner.refresh();if(list!=null&&list.getAdapter()!=null&&tab.equals("On now"))list.getAdapter().notifyDataSetChanged();}
                    drain();});});
        }
    }

    void onNow(){
        list=new RecyclerView(a);list.setLayoutManager(new GridLayoutManager(a,4));list.setItemAnimator(null);list.setClipToPadding(false);list.setPadding(0,a.dp(6),0,a.dp(20));
        list.setAdapter(new Tiles());content.addView(list,new LinearLayout.LayoutParams(-1,-1));summary();
        titleLine.setText("On now");metaLine.setText(view);description.setText("What's on across "+shown.size()+" channels. Select a programme to watch.");
        need(shown.subList(0,Math.min(shown.size(),60)),LiveGrid.floor(now()),now()+1);
    }
    class Holder extends RecyclerView.ViewHolder {final LinearLayout card;final ImageView image;final TextView title,sub;final ProgressBar bar;
        Holder(LinearLayout card,ImageView image,TextView title,TextView sub,ProgressBar bar){super(card);this.card=card;this.image=image;this.title=title;this.sub=sub;this.bar=bar;}}
    class Tiles extends RecyclerView.Adapter<Holder>{
        public int getItemCount(){return shown.size();}
        public Holder onCreateViewHolder(ViewGroup parent,int type){
            LinearLayout card=a.column();card.setFocusable(true);card.setClickable(true);LinearLayout column=card;
            ImageView image=new ImageView(a);image.setScaleType(ImageView.ScaleType.CENTER_CROP);column.addView(image,new LinearLayout.LayoutParams(-1,a.dp(100)));
            ProgressBar bar=new ProgressBar(a,null,android.R.attr.progressBarStyleHorizontal);bar.setMax(1000);bar.setProgressTintList(android.content.res.ColorStateList.valueOf(TvStyle.ACCENT));column.addView(bar,new LinearLayout.LayoutParams(-1,a.dp(3)));
            TextView title=a.text("",13,MainActivity.INK);title.setMaxLines(1);title.setEllipsize(TextUtils.TruncateAt.END);column.addView(title);
            TextView sub=a.text("",11,TvStyle.SECONDARY);sub.setMaxLines(1);sub.setEllipsize(TextUtils.TruncateAt.END);column.addView(sub);
            a.style.poster(card,image,title);RecyclerView.LayoutParams lp=new RecyclerView.LayoutParams(-1,-2);lp.setMargins(a.dp(6),a.dp(6),a.dp(6),a.dp(10));card.setLayoutParams(lp);
            return new Holder(card,image,title,sub,bar);
        }
        public void onBindViewHolder(Holder h,int position){
            LiveGrid.Row row=shown.get(position);long now=now();JSONObject p=cache.at(row.id,now);
            h.title.setText(p==null?row.name:p.optString("title"));h.sub.setText(row.label()+(p==null?"":"  ·  until "+shortClock(p.optLong("end"))));
            h.bar.setProgress(p==null?0:(int)((now-p.optLong("start"))*1000/Math.max(1,p.optLong("end")-p.optLong("start"))));
            String path=p==null?"":p.optString("art");h.image.setScaleType(path.isEmpty()?ImageView.ScaleType.FIT_CENTER:ImageView.ScaleType.CENTER_CROP);
            if(!path.isEmpty())Glide.with(a).load(proxied(path)).into(h.image);else if(!row.logo.isEmpty())Glide.with(a).load(proxied(row.logo)).into(h.image);else Glide.with(a).clear(h.image);
            h.card.setTag(row.id);h.card.setContentDescription(row.label()+", "+h.title.getText());
            h.card.setOnClickListener(v->tune(row.json,"channel",false));h.card.setOnLongClickListener(v->{channelMenu(row,p);return true;});
            h.card.setOnFocusChangeListener((v,f)->{if(f){focused=row.id;titleLine.setText(h.title.getText());channelLine.setText(row.label()+"  ·  "+row.genre);metaLine.setText(p==null?"":meta(p,now()));description.setText(p==null?"":p.optString("description"));}});
            if(position%12==0)need(shown.subList(position,Math.min(shown.size(),position+40)),LiveGrid.floor(now),now+1);
        }
    }

    void sports(){
        titleLine.setText("Sports");metaLine.setText("Fixtures and 24/7 sports streams from your live sources");
        for(String label:new String[]{"live","today","upcoming","all"})chip(chips,label.substring(0,1).toUpperCase(Locale.ROOT)+label.substring(1),mode.equals(label),()->{mode=label;show();});
        chip(chips,sport.isEmpty()?"All sports":sport,false,()->choose("Sport",Arrays.asList("","football","basketball","american-football","hockey","baseball","motor-sports","fight","tennis","rugby","golf","cricket","Sport"),v->{sport=v;show();}));
        list=new RecyclerView(a);list.setLayoutManager(new LinearLayoutManager(a));list.setItemAnimator(null);content.addView(list,new LinearLayout.LayoutParams(-1,-1));
        status.setText("Loading sports…");
        call("/v1/live/events?mode="+mode+"&sport="+enc(sport)+"&timezone="+enc(TimeZone.getDefault().getID())+"&offset=0&limit=100",null,value->{items.clear();items.addAll(Net.objects(value.optJSONArray("events")));
            status.setText(items.isEmpty()?"No events in this view. Try All or another sport.":items.size()+" of "+value.optInt("total",items.size())+" events · Select to watch");list.setAdapter(new Events());});
    }
    class Events extends RecyclerView.Adapter<RecyclerView.ViewHolder>{
        public int getItemCount(){return items.size();}
        public RecyclerView.ViewHolder onCreateViewHolder(ViewGroup parent,int type){Button b=a.button("",()->{});b.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);b.setMaxLines(2);RecyclerView.LayoutParams lp=new RecyclerView.LayoutParams(-1,a.dp(58));lp.setMargins(0,a.dp(3),0,a.dp(3));b.setLayoutParams(lp);return new RecyclerView.ViewHolder(b){};}
        public void onBindViewHolder(RecyclerView.ViewHolder h,int position){
            JSONObject e=items.get(position);Button b=(Button)h.itemView;boolean live=e.optBoolean("live");
            SpannableStringBuilder text=new SpannableStringBuilder();if(live){text.append("● LIVE  ");text.setSpan(new ForegroundColorSpan(TvStyle.ACCENT),0,7,0);}
            text.append(e.optString("name")).append("\n").append(clock(e.optLong("start"))).append("  ·  ").append(e.optString("sport")).append(e.optString("league").isEmpty()?"":"  ·  "+e.optString("league"));
            b.setText(text);b.setOnClickListener(v->event(e));b.setOnLongClickListener(v->{event(e);return true;});
        }
    }

    interface Choice {void pick(String value);}
    void choose(String title,List<String> values,Choice action){String[] labels=new String[values.size()];for(int i=0;i<labels.length;i++)labels[i]=values.get(i).isEmpty()?"All":values.get(i);new AlertDialog.Builder(a).setTitle(title).setItems(labels,(d,i)->action.pick(values.get(i))).setNegativeButton("Cancel",null).show();}
    void more(){
        boolean all=a.prefs.getBoolean("live:allListings",false);
        List<String> labels=new ArrayList<>(Arrays.asList("Jump to now","Go to day…","Go to channel number…",all?"Hide channels without listings":"Show channels without listings","Hidden channels","Manage live sources","Retry / refresh guide"));
        new AlertDialog.Builder(a).setTitle("Live TV").setItems(labels.toArray(new String[0]),(d,i)->{
            if(i==0&&guide!=null)guide.jumpToNow();
            if(i==1)day();
            if(i==2)number();
            if(i==3){a.prefs.edit().putBoolean("live:allListings",!all).apply();filter();}
            if(i==4){view=LiveGrid.HIDDEN;filter();}
            if(i==5)sources();
            if(i==6){etag="";cache.programmes.clear();cache.loaded.clear();show();}
        }).setNegativeButton("Close",null).show();
    }
    void day(){List<String> labels=new ArrayList<>();long now=now();for(int i=0;i<7;i++)labels.add(i==0?"Today":i==1?"Tomorrow":new SimpleDateFormat("EEEE d MMMM",Locale.getDefault()).format(new Date((now+i*86400)*1000)));
        new AlertDialog.Builder(a).setTitle("Go to day").setItems(labels.toArray(new String[0]),(d,i)->{if(guide!=null){guide.jumpTo(i==0?now:now+i*86400);guide.requestFocus();}}).setNegativeButton("Cancel",null).show();}
    void number(){EditText input=new EditText(a);input.setInputType(android.text.InputType.TYPE_CLASS_NUMBER);input.setHint("Channel number, for example 101");
        new AlertDialog.Builder(a).setTitle("Go to channel").setView(a.dialogForm(input)).setPositiveButton("Go",(d,w)->{if(guide==null)return;guide.digits=input.getText().toString().replaceAll("\\D","");guide.jump();guide.requestFocus();}).setNegativeButton("Cancel",null).show();}

    /** Channel names match locally; programme titles come from the proxy's seven-day search. */
    void search(){EditText input=new EditText(a);input.setSingleLine();input.setHint("Channel or programme title");
        new AlertDialog.Builder(a).setTitle("Search Live TV").setView(a.dialogForm(input)).setPositiveButton("Search",(d,w)->{String q=input.getText().toString().trim();if(!q.isEmpty())results(q);}).setNegativeButton("Cancel",null).show();}
    void results(String q){
        if(content==null)return;searching=true;guide=null;content.removeAllViews();chips.removeAllViews();chip(chips,"‹ Back to guide",false,this::closeSearch);
        titleLine.setText("Search: "+q);metaLine.setText("");description.setText("Channels and programmes in the next seven days.");status.setText("Searching…");
        LinearLayout column=a.column();ScrollView scroll=new ScrollView(a);scroll.addView(column);content.addView(scroll,new LinearLayout.LayoutParams(-1,-1));
        int matches=0;for(LiveGrid.Row r:rows)if(r.name.toLowerCase(Locale.ROOT).contains(q.toLowerCase(Locale.ROOT))&&matches++<12)column.addView(result(r.label(),"Channel · "+r.genre,()->tune(r.json,"channel",false)),new LinearLayout.LayoutParams(-1,a.dp(54)));
        call("/v1/live/search?q="+enc(q)+"&country="+enc(country),null,value->{
            List<JSONObject> found=Net.objects(value.optJSONArray("results"));status.setText(found.size()+" programmes"+(found.size()>=100?" (first 100)":""));
            for(JSONObject p:found){LiveGrid.Row row=LiveGrid.find(rows,p.optString("row"));if(row==null)continue;
                String when=p.optBoolean("live")?"On now":clock(p.optLong("start"));String episode=p.optString("episode");
                column.addView(result(p.optString("title")+(episode.isEmpty()?"":"  ·  "+episode),when+"  ·  "+row.label(),()->{if(p.optBoolean("live"))tune(row.json,"channel",false);else programme(row,p);}),new LinearLayout.LayoutParams(-1,a.dp(54)));}
            if(column.getChildCount()==0)status.setText("No channels or programmes match \""+q+"\".");else column.getChildAt(0).requestFocus();
        });
    }
    Button result(String title,String sub,Runnable action){Button b=a.button(title+"\n"+sub,action);b.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);b.setMaxLines(2);b.setTextSize(13);return b;}
    void closeSearch(){searching=false;content();}
    /** Back inside Live TV: leave search, then return the guide to now. False lets the app go Home. */
    boolean back(){
        if(searching){closeSearch();return true;}
        if(guide!=null&&!guide.atNow()){guide.jumpToNow();guide.requestFocus();return true;}
        return false;
    }

    void programme(LiveGrid.Row row,JSONObject p){long now=now(),start=p.optLong("start");String episode=p.optString("episode"),sub=p.optString("subtitle");
        AlertDialog.Builder dialog=new AlertDialog.Builder(a).setTitle(p.optString("title")).setMessage(row.label()+"\n"+clock(start)+" - "+shortClock(p.optLong("end"))+(episode.isEmpty()?"":"  ·  "+episode)+(sub.isEmpty()?"":"\n"+sub)+"\n\n"+p.optString("description"));
        if(start<=now&&p.optLong("end")>now)dialog.setPositiveButton("Watch",(d,w)->tune(row.json,"channel",false));
        else if(start>now){dialog.setPositiveButton(reminderKeys().contains(row.id+":"+start)?"Remove reminder":"Remind me",(d,w)->{remind(row.json,"channel",start,p.optString("title"));if(guide!=null){guide.reminders=reminderKeys();guide.invalidate();info();}});dialog.setNeutralButton("Watch channel now",(d,w)->tune(row.json,"channel",false));}
        dialog.setNegativeButton("Back",null).show();}
    void event(JSONObject event){AlertDialog.Builder dialog=new AlertDialog.Builder(a).setTitle(event.optString("name")).setMessage(clock(event.optLong("start"))+"\n"+event.optString("sport")+" · "+event.optString("source"));dialog.setPositiveButton("Watch / find sources",(d,w)->tune(event,"event",false));if(event.optLong("start")>now())dialog.setNeutralButton("Toggle reminder",(d,w)->remind(event,"event",event.optLong("start"),event.optString("name")));dialog.setNegativeButton("Back",null).show();}
    void channelMenu(LiveGrid.Row row,JSONObject p){
        boolean favourite=row.in(saved("favourites")),hidden=saved("hidden").containsAll(row.members);
        List<String> labels=new ArrayList<>(Arrays.asList("Watch "+row.name,favourite?"Remove from favourites":"Add to favourites",hidden?"Unhide channel":"Hide channel"));
        if(p!=null)labels.add("Programme details");
        if(view.equals(LiveGrid.FAVOURITES)&&favourite)labels.add("Move to top of favourites");
        labels.addAll(Arrays.asList("Map programme guide","Choose source"));
        new AlertDialog.Builder(a).setTitle(row.label()).setItems(labels.toArray(new String[0]),(d,i)->{String choice=labels.get(i);
            if(i==0)tune(row.json,"channel",false);
            if(choice.endsWith("favourites")&&!choice.startsWith("Move")){Set<String> values=saved("favourites");if(favourite){values.removeAll(row.members);values.remove(row.id);}else values.add(row.id);a.prefs.edit().putStringSet("live:favourites",values).apply();filter();}
            if(choice.endsWith("channel")&&!choice.startsWith("Watch")){Set<String> values=saved("hidden");if(hidden){values.removeAll(row.members);values.remove(row.id);}else values.addAll(row.members);a.prefs.edit().putStringSet("live:hidden",values).apply();filter();}
            if(choice.equals("Programme details"))programme(row,p);
            if(choice.startsWith("Move")){JSONArray order=new JSONArray().put(row.id);for(String id:list("live:order"))if(!row.is(id))order.put(id);a.prefs.edit().putString("live:order",order.toString()).apply();filter();}
            if(choice.equals("Map programme guide"))mapping(row.json);
            if(choice.equals("Choose source"))chooseSource(row.json,"channel");
        }).setNegativeButton("Close",null).show();
    }
    void mapping(JSONObject channel){
        new AlertDialog.Builder(a).setTitle("Map programme guide").setItems(new String[]{"Find guide channel","Enter channel ID"},(d,i)->{if(i==1){manualMapping(channel);return;}EditText search=new EditText(a);search.setSingleLine();search.setHint("Channel name in the programme guide");search.setText(channel.optString("name").replaceAll("\\s*\\([^)]*\\)","").trim());new AlertDialog.Builder(a).setTitle("Find guide channel").setView(a.dialogForm(search)).setPositiveButton("Search",(w,n)->call("/v1/live/guide-channels?q="+enc(search.getText().toString().trim()),null,value->{List<JSONObject> matches=Net.objects(value.optJSONArray("channels"));if(matches.isEmpty()){a.toast("No matching guide channel. Try a shorter name or add an XMLTV guide.");return;}String[] names=new String[matches.size()];for(int j=0;j<names.length;j++)names[j]=matches.get(j).optString("name")+" / "+matches.get(j).optString("source");new AlertDialog.Builder(a).setTitle("Choose guide channel").setItems(names,(dialog,j)->{JSONObject chosen=matches.get(j);call("/v1/live/mapping",json("channel_id",channel.optString("id"),"epg_id",chosen.optString("epg_id"),"source",chosen.optString("source")),r->remapped(channel));}).setNegativeButton("Cancel",null).show();})).setNegativeButton("Cancel",null).show();}).show();
    }
    void manualMapping(JSONObject channel){EditText epg=new EditText(a);epg.setHint("Exact XMLTV channel ID");epg.setText(channel.optString("epg_id"));EditText source=new EditText(a);source.setHint("Guide source ID, or blank for automatic");new AlertDialog.Builder(a).setTitle("Map programme guide").setView(a.dialogForm(epg,source)).setPositiveButton("Save",(d,w)->call("/v1/live/mapping",json("channel_id",channel.optString("id"),"epg_id",epg.getText().toString().trim(),"source",source.getText().toString().trim()),v->remapped(channel))).setNegativeButton("Cancel",null).show();}
    void remapped(JSONObject channel){String id=channel.optString("id");cache.programmes.remove(id);cache.loaded.keySet().removeIf(k->k.startsWith(id+":"));a.toast("Guide mapping saved");if(guide!=null)guide.changed();}

    void saveView(){if(!a.page.equals("live"))return;savedRoot=a.root;savedBody=a.body;savedNav=a.nav;savedFocus=a.getCurrentFocus();}
    void restore(){cancel();a.generation++;if(savedRoot!=null){a.page="live";a.root=savedRoot;a.body=savedBody;a.nav=savedNav;if(savedRoot.getParent() instanceof ViewGroup)((ViewGroup)savedRoot.getParent()).removeView(savedRoot);a.setContentView(savedRoot);
        if(guide!=null){guide.playing=playing==null?"":playing.optString("id");guide.reminders=reminderKeys();guide.invalidate();}if(savedFocus!=null)savedFocus.post(savedFocus::requestFocus);savedRoot=null;}else show();}
    void tune(JSONObject item,String kind,boolean recovery){
        saveView();if(a.playback!=null){a.playback.close();a.playback=null;}dockedRoot=null;banner.hide();
        if(!recovery){excluded.clear();retried=false;currentStream="";}playing=item;playingKind=kind;
        a.shell("liveLoading");a.heading((item.optInt("n")>0?item.optInt("n")+"  ":"")+item.optString("name"),"Finding a live stream on your server");TextView message=a.text("Checking available sources…",15,MainActivity.MUTED);loading=message;a.body.addView(message);a.body.addView(a.button("Back",this::restore));a.body.addView(a.button("Retry",()->tune(item,kind,false)));
        JSONObject payload=json("kind",kind,"id",item.optString("id"),"preferred",currentStream);try{payload.put("excluded",new JSONArray(excluded));}catch(Exception ignored){}
        call("/v1/live/resolve",payload,value->{JSONObject stream=value.optJSONObject("stream");if(stream==null){message.setText(value.optString("message","No playable stream. Retry or choose another channel."));return;}currentStream=stream.optString("stream_id");stream.put("live",true);a.selected=json("id",item.optString("id"),"name",item.optString("name"),"type","live");a.videoId="live:"+item.optString("id");a.videoLabel=(item.optInt("n")>0?item.optInt("n")+"  ":"")+item.optString("name");a.automatic=false;
            if(kind.equals("channel"))recent(item.optString("id"));
            JSONObject current=cache.at(item.optString("id"),now());if(current!=null)a.videoLabel+=" · "+current.optString("title");
            a.play(stream);
            LiveGrid.Row tuned=kind.equals("channel")?playingRow():null;if(tuned!=null)a.handler.post(()->banner.show(tuned));
        },failure->{
            // A grouped row can vanish when its sources change; its first member is still a channel.
            JSONArray members=item.optJSONArray("members");
            if(failure.contains("HTTP 404")&&item.optString("id").startsWith("g:")&&members!=null&&members.length()>0){try{tune(new JSONObject(item.toString()).put("id",members.optString(0)),kind,recovery);}catch(Exception ignored){}return;}
            message.setText(failure+"  Use Retry to try again.");
        });
    }
    void recent(String id){JSONArray order=new JSONArray().put(id);for(String old:list("live:recentOrder"))if(!old.equals(id)&&order.length()<30)order.put(old);a.prefs.edit().putString("live:recentOrder",order.toString()).apply();}
    void chooseSource(JSONObject item,String kind){
        saveView();if(a.playback!=null){a.playback.close();a.playback=null;}
        a.shell("liveLoading");a.heading(item.optString("name"),"Choose a playback source");TextView message=a.text("Loading source choices...",14,MainActivity.MUTED);loading=message;a.body.addView(message);a.body.addView(a.button("Back",this::restore));
        call("/v1/live/options?kind="+kind+"&id="+enc(item.optString("id")),null,value->{List<JSONObject> sources=Net.objects(value.optJSONArray("sources"));message.setText(sources.isEmpty()?"No source links are available right now.":"Choose a source. Availability is checked when you play.");for(JSONObject source:sources){Button b=a.button(source.optString("name")+" / "+source.optString("host"),()->{excluded.clear();retried=false;currentStream=source.optString("id");tune(item,kind,true);});b.setMaxLines(2);a.body.addView(b,new LinearLayout.LayoutParams(-1,a.dp(60)));}},failure->message.setText(failure+"  Go back and try again."));
    }
    void nowNext(){if(playing==null)return;long now=now();String id=playing.optString("id");JSONObject current=cache.at(id,now),next=cache.after(id,current==null?now:current.optLong("start"));
        new AlertDialog.Builder(a).setTitle(playing.optString("name")).setMessage((current==null?"No programme information":"Now: "+current.optString("title")+" · until "+shortClock(current.optLong("end"))+"\n\n"+current.optString("description"))+(next==null?"":"\n\nNext: "+next.optString("title")+" · "+shortClock(next.optLong("start")))).setPositiveButton("Back",null).show();}
    boolean recover(){if(playing==null)return false;if(a.playback!=null&&a.playback.docked){stopPreview();a.toast("Preview stopped: this stream is unavailable. Select the channel to try again.");return true;}if(!retried)retried=true;else excluded.add(currentStream);if(excluded.size()>12){a.closePlayer();a.toast("Live sources unavailable. Please retry later.");return true;}tune(playing,playingKind,true);return true;}
    /** Channel up/down while watching: the next row in the guide's current view, by number. */
    void nextChannel(int direction){if(!playingKind.equals("channel")||playing==null)return;List<LiveGrid.Row> order=shown.isEmpty()?rows:shown;
        for(int i=0;i<order.size();i++)if(order.get(i).is(playing.optString("id"))){LiveGrid.Row next=order.get((i+direction+order.size())%order.size());focused=next.id;if(guide!=null)guide.setRows(order,next.id);tune(next.json,"channel",false);return;}}
    void sources(){LiveSources.show(this);}
    LiveGrid.Row playingRow(){return playing==null?null:LiveGrid.find(rows,playing.optString("id"));}

    /** Back or TV guide from full-screen live TV: the guide returns, on the playing channel, with that channel
     *  still playing in the preview box. Browser-hosted streams cannot be resized, so they close instead. */
    void dock(){
        PlayerScreen p=a.playback;if(p==null)return;
        if(p.player==null||p.frame==null||!p.stream.optBoolean("live")){a.closePlayer();return;}
        banner.hide();p.dock(new android.graphics.Rect(0,0,a.dp(196),a.dp(110)));
        if(savedRoot==null||guide==null){show();return;}
        cancel();a.generation++;a.root=savedRoot;a.body=savedBody;a.nav=savedNav;savedRoot=null;a.page="live";attach(p);
        LiveGrid.Row row=playingRow();guide.playing=playing==null?"":playing.optString("id");guide.reminders=reminderKeys();
        if(row!=null)guide.setRows(guide.rows,row.id);else guide.changed();
        LiveGuide g=guide;g.post(g::requestFocus);
    }
    void attach(PlayerScreen p){
        if(dockedRoot!=null&&dockedRoot.getParent()==p.frame)p.frame.removeView(dockedRoot);
        if(a.root.getParent() instanceof ViewGroup)((ViewGroup)a.root.getParent()).removeView(a.root);
        p.frame.addView(a.root,0,new FrameLayout.LayoutParams(-1,-1));dockedRoot=a.root;a.page="live";
        // Resizing the player inside a layout pass would request layout mid-pass, so it is posted.
        FrameLayout box=preview;box.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->box.post(()->place(p,box)));box.post(()->place(p,box));
    }
    /** Fits the docked player over the preview box (frame coordinates). */
    void place(PlayerScreen p,FrameLayout box){
        if(a.playback!=p||!p.docked||box!=preview||!box.isAttachedToWindow()||box.getWidth()==0)return;
        int[] at=new int[2],origin=new int[2];box.getLocationInWindow(at);p.frame.getLocationInWindow(origin);
        p.dock(new android.graphics.Rect(at[0]-origin[0],at[1]-origin[1],at[0]-origin[0]+box.getWidth(),at[1]-origin[1]+box.getHeight()));
    }
    /** Select on the previewed channel: back to full screen with the same stream. */
    void fullScreen(){
        PlayerScreen p=a.playback;if(p==null||!p.docked)return;
        saveView();if(dockedRoot!=null&&dockedRoot.getParent()==p.frame)p.frame.removeView(dockedRoot);dockedRoot=null;
        a.page="player";p.undock();LiveGrid.Row row=playingRow();if(row!=null)a.handler.post(()->banner.show(row));
    }
    /** Stops the preview, releasing its stream, and keeps the guide on screen. */
    void stopPreview(){
        PlayerScreen p=a.playback;if(p==null||!p.docked)return;
        if(a.root.getParent() instanceof ViewGroup)((ViewGroup)a.root.getParent()).removeView(a.root);
        closePreview();a.setContentView(a.root);a.page="live";
        if(guide!=null){guide.playing="";guide.invalidate();guide.requestFocus();}info();
    }
    /** Leaving Live TV: the preview's stream is released with the old screen. */
    void closePreview(){PlayerScreen p=a.playback;if(p==null||!p.docked)return;p.close();a.playback=null;dockedRoot=null;a.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);}

    Set<String> reminderKeys(){Set<String> keys=new HashSet<>();for(JSONObject r:Net.objects(a.arrayPref("live:reminders")))keys.add(r.optString("key"));return keys;}
    void remind(JSONObject item,String kind,long start,String title){JSONArray out=new JSONArray();String key=item.optString("id")+":"+start;boolean removed=false;for(JSONObject r:Net.objects(a.arrayPref("live:reminders"))){if(r.optString("key").equals(key))removed=true;else out.put(r);}if(!removed)try{out.put(new JSONObject().put("key",key).put("item",item).put("kind",kind).put("start",start).put("title",title));}catch(Exception ignored){}a.prefs.edit().putString("live:reminders",out.toString()).apply();a.toast(removed?"Reminder removed":"Reminder set for five minutes before start while KMay is open");}
    void checkReminders(long now){JSONArray remaining=new JSONArray();JSONObject due=null;for(JSONObject r:Net.objects(a.arrayPref("live:reminders"))){long start=r.optLong("start");if(start<now-60)continue;if(start-300<=now&&due==null&&(reminderDialog==null||!reminderDialog.isShowing()))due=r;else remaining.put(r);}a.prefs.edit().putString("live:reminders",remaining.toString()).apply();if(due!=null){JSONObject r=due;reminderDialog=new AlertDialog.Builder(a).setTitle("Starting soon").setMessage(r.optString("title")+" · "+clock(r.optLong("start"))).setPositiveButton("Watch",(d,w)->tune(r.optJSONObject("item"),r.optString("kind"),false)).setNegativeButton("Dismiss",null).show();}}
    void cancel(){requestId++;fetchId++;fetching=0;queue.clear();pending.clear();for(android.os.CancellationSignal s:new ArrayList<>(fetches))s.cancel();fetches.clear();a.handler.removeCallbacks(info);a.handler.removeCallbacks(need);a.handler.removeCallbacks(artwork);if(request!=null)request.cancel(true);if(cancellation!=null)cancellation.cancel();}
    void close(){cancel();a.handler.removeCallbacks(reminders);if(reminderDialog!=null)reminderDialog.dismiss();}
}
