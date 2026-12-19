package uk.kmay.media;

import android.app.AlertDialog;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.content.res.ColorStateList;
import android.view.*;
import android.widget.*;
import androidx.recyclerview.widget.*;
import com.bumptech.glide.Glide;
import org.json.*;
import java.util.*;

/** TV presentation. Source resolution and the two playback engines stay in their existing owners. */
final class BrowserScreen {
    final MainActivity a;
    final LibraryStore store;
    final Map<String,List<JSONObject>> cache=new HashMap<>();
    final List<RecyclerView> rails=new ArrayList<>();
    Snapshot origin;
    String sort="Recommended",watchFilter="All",collection="";
    boolean browse=false;
    CatalogRepository.Catalog activeCatalog;
    /** Home and Discover only; null on every other page. */
    Billboard billboard;
    Billboard.RowScroller scroller;
    FrameLayout detailHero;
    final Map<String,Integer> seasons=new HashMap<>();
    static final List<String> HOME_ROWS=Arrays.asList("Continue watching","Top 10 in the UK","My list","Films","Series","Open films","Add-on catalogues");
    static final String TOP_SHOW="NO. 1 SHOW IN THE UK ON NETFLIX";
    /** Catalogue lists are reused for a while, then fetched again so a TV left on for days still shows current charts. */
    static final long CACHE_MS=6*60*60*1000L;
    final Map<String,Long> cachedAt=new HashMap<>();

    BrowserScreen(MainActivity a){this.a=a;store=new LibraryStore(a.prefs);}
    static final class Snapshot {
        LinearLayout root,body,nav; View focus; String page; List<RecyclerView> rails; Billboard billboard;
    }
    void capture(){
        if(!Arrays.asList("home","library","catalog","discover").contains(a.page))return;
        origin=new Snapshot();origin.root=a.root;origin.body=a.body;origin.nav=a.nav;
        origin.focus=a.getCurrentFocus();origin.page=a.page;origin.rails=new ArrayList<>(rails);origin.billboard=billboard;
    }
    boolean restore(){
        if(origin==null)return false;
        Snapshot s=origin;origin=null;a.generation++;a.page=s.page;a.root=s.root;a.body=s.body;a.nav=s.nav;
        a.setContentView(s.root);rails.clear();rails.addAll(s.rails);billboard=s.billboard;
        // Which title had focus, read before any rebinding.
        RecyclerView focusRail=s.focus!=null&&rails.contains(s.focus.getParent())?(RecyclerView)s.focus.getParent():null;
        String focusKey=null;
        if(focusRail!=null&&focusRail.getAdapter() instanceof Posters){Posters p=(Posters)focusRail.getAdapter();int i=focusRail.getChildLayoutPosition(s.focus);if(i>=0&&i<p.items.size())focusKey=LibraryStore.key(p.items.get(i));}
        boolean moved=false;
        for(RecyclerView rail:rails)if(rail.getAdapter() instanceof Posters){
            Posters adapter=(Posters)rail.getAdapter();
            List<JSONObject> fresh=adapter.localKey.isEmpty()?adapter.items:Net.objects(store.array(adapter.localKey));
            // Unchanged titles are rebound in place (progress, watched marks); notifyDataSetChanged could give the
            // focused view another title. Only a list that really changed (Continue watching after playback) is reset.
            if(sameTitles(adapter.items,fresh)){if(fresh!=adapter.items){adapter.items.clear();adapter.items.addAll(fresh);}adapter.notifyItemRangeChanged(0,adapter.items.size());}
            else{adapter.items.clear();adapter.items.addAll(fresh);adapter.notifyDataSetChanged();moved|=rail==focusRail;}
        }
        if(moved){
            Posters p=(Posters)focusRail.getAdapter();int index=0;
            for(int i=0;i<p.items.size();i++)if(LibraryStore.key(p.items.get(i)).equals(focusKey)){index=i;break;}
            int target=index;focusRail.scrollToPosition(target);
            focusRail.post(()->{RecyclerView.ViewHolder h=focusRail.findViewHolderForAdapterPosition(target);if(h!=null)h.itemView.requestFocus();});
            return true;
        }
        // The focused poster's trailer carries on from details.
        if(billboard!=null)billboard.refocus(s.focus);
        if(s.focus!=null)s.focus.post(s.focus::requestFocus);
        return true;
    }
    static boolean sameTitles(List<JSONObject> before,List<JSONObject> after){
        if(before.size()!=after.size())return false;
        for(int i=0;i<before.size();i++)if(!LibraryStore.key(before.get(i)).equals(LibraryStore.key(after.get(i))))return false;
        return true;
    }
    void navigate(String destination){
        origin=null;a.query="";a.genre="";a.filter="";a.searchOrigin=false;
        switch(destination){
            case "Discover":discover();break;
            case "Films":a.filter="movie";a.home();break;
            case "Live TV":a.liveScreen.show();break;
            case "Series":a.filter="series";a.home();break;
            case "My list":a.library();break;
            case "Search":a.search();break;
            case "Settings":a.settings();break;
            default:a.home();
        }
    }
    void shell(String page){
        // Leaving the guide stops a live preview; Live TV itself rebuilds around it (LiveScreen.show).
        if(a.liveScreen!=null)a.liveScreen.closePreview();
        build(page);a.setContentView(a.root);
    }
    /** The page shell (sidebar and an empty body) without showing it, so Live TV can sit under a docked player. */
    void build(String page){
        a.trailer.orphan();billboard=null;detailHero=null;
        if(a.liveScreen!=null)a.liveScreen.cancel();
        if(a.comparison!=null)a.comparison.cancel();
        if(a.searchScreen!=null&&!page.equals("search"))a.searchScreen.hide();
        if(page.equals("home")||page.equals("library")||page.equals("settings"))a.searchOrigin=false;
        a.generation++;a.page=page;rails.clear();
        a.root=a.row();a.root.setGravity(Gravity.TOP);a.root.setBackgroundColor(MainActivity.BG);
        // The TV guide needs the width, so Live TV always starts with the compact sidebar.
        boolean[] compactState={a.prefs.getBoolean("sidebarCompact",false)||page.startsWith("live")};boolean compact=compactState[0];
        a.nav=a.column();a.nav.setPadding(a.dp(16),a.dp(18),a.dp(16),a.dp(16));a.nav.setBackgroundColor(MainActivity.BG);
        ScrollView side=new ScrollView(a);side.setVerticalScrollBarEnabled(false);side.addView(a.nav);
        // Android 8+ greys out a focused container that has no focus drawable of its own; our items show focus themselves.
        if(android.os.Build.VERSION.SDK_INT>=26)side.setDefaultFocusHighlightEnabled(false);
        a.root.addView(side,new LinearLayout.LayoutParams(a.dp(compact?76:168),-1));
        ImageView brand=new ImageView(a);brand.setImageResource(compact?R.drawable.kmay_mark:R.drawable.kmay_wordmark);brand.setContentDescription("KMay");brand.setScaleType(ImageView.ScaleType.FIT_START);brand.setPadding(a.dp(12),a.dp(14),0,a.dp(11));
        a.nav.addView(brand,new LinearLayout.LayoutParams(-1,a.dp(51)));
        TextView caption=a.text("PERSONAL CINEMA",8,MainActivity.MUTED);a.style.label(caption);caption.setTextSize(8);caption.setPadding(a.dp(12),0,0,a.dp(20));caption.setVisibility(compact?View.GONE:View.VISIBLE);a.nav.addView(caption);
        String selected=page.equals("discover")||page.equals("details")&&origin!=null&&"discover".equals(origin.page)?"Discover":page.startsWith("live")?"Live TV":page.equals("search")?"Search":page.equals("settings")||page.equals("customize")||page.equals("sourceSettings")?"Settings":page.equals("library")?"My list":a.filter.equals("movie")?"Films":a.filter.equals("series")?"Series":"Home";
        String[] names={"Home","Discover","Films","Series","Live TV","My list","Search","Settings"};
        List<Button> buttons=new ArrayList<>();
        for(String name:names){
            Button button=a.button(compact?"":name,()->navigate(name));button.setContentDescription(name);button.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);button.setTextSize(14);button.setCompoundDrawablePadding(a.dp(14));button.setPadding(a.dp(12),0,a.dp(8),0);
            boolean active=selected.equals(name);button.setTextColor(TvStyle.focusText(active?MainActivity.INK:MainActivity.MUTED));if(active)button.setTypeface(Typeface.create("sans-serif",Typeface.BOLD));
            button.setCompoundDrawables(a.style.icon(name,active?MainActivity.INK:MainActivity.MUTED,MainActivity.INK),null,null,null);
            button.setBackground(a.style.navBackground(active));a.nav.addView(button,navParams(44));buttons.add(button);
        }
        List<Button> pins=new ArrayList<>();List<String> pinNames=new ArrayList<>();
        for(String key:store.strings("pinnedCatalogs",Collections.emptyList()))for(CatalogRepository.Catalog cat:CatalogRepository.addons(store))if(cat.key.equals(key)){
            Button b=a.button(compact?"":cat.name,()->catalog(cat));b.setContentDescription(cat.name);b.setMaxLines(1);b.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);b.setTextSize(14);b.setPadding(a.dp(12),0,a.dp(8),0);b.setTextColor(TvStyle.focusText(MainActivity.MUTED));
            b.setCompoundDrawables(a.style.icon("Catalogue",MainActivity.MUTED,MainActivity.INK),null,null,null);b.setCompoundDrawablePadding(a.dp(14));b.setBackground(a.style.navBackground(false));a.nav.addView(b,navParams(44));pins.add(b);pinNames.add(cat.name);
        }
        View gap=new View(a);a.nav.addView(gap,new LinearLayout.LayoutParams(1,a.dp(14)));
        Button toggle=a.button(compact?"":"Collapse",()->{});toggle.setTextSize(11);toggle.setTextColor(TvStyle.focusText(MainActivity.MUTED));toggle.setContentDescription("Toggle sidebar");toggle.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);toggle.setCompoundDrawablePadding(a.dp(14));toggle.setPadding(a.dp(12),0,0,0);toggle.setCompoundDrawables(a.style.icon(compact?"Expand":"Collapse",MainActivity.MUTED),null,null,null);a.style.secondary(toggle);a.nav.addView(toggle,navParams(40));
        toggle.setOnClickListener(v->{
            boolean value=!compactState[0];compactState[0]=value;if(!page.startsWith("live"))a.prefs.edit().putBoolean("sidebarCompact",value).apply();
            LinearLayout.LayoutParams lp=(LinearLayout.LayoutParams)side.getLayoutParams();lp.width=a.dp(value?76:168);side.setLayoutParams(lp);brand.setImageResource(value?R.drawable.kmay_mark:R.drawable.kmay_wordmark);caption.setVisibility(value?View.GONE:View.VISIBLE);
            for(int i=0;i<buttons.size();i++)buttons.get(i).setText(value?"":names[i]);for(int i=0;i<pins.size();i++)pins.get(i).setText(value?"":pinNames.get(i));toggle.setText(value?"":"Collapse");toggle.setCompoundDrawables(a.style.icon(value?"Expand":"Collapse",MainActivity.MUTED),null,null,null);
        });
        ScrollView scroll=scroller=new Billboard.RowScroller(a);scroll.setFillViewport(true);scroll.setClipToPadding(false);scroll.setVerticalScrollBarEnabled(false);
        if(android.os.Build.VERSION.SDK_INT>=26)scroll.setDefaultFocusHighlightEnabled(false);
        // No padding clip, so the hero can run full-bleed and focused posters can zoom past the edges.
        a.body=a.column();a.body.setPadding(a.dp(26),a.dp(26),a.dp(30),a.dp(36));a.body.setClipToPadding(false);scroll.addView(a.body);
        a.root.addView(scroll,new LinearLayout.LayoutParams(0,-1,1));
    }
    LinearLayout.LayoutParams navParams(int height){LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,a.dp(height));lp.setMargins(0,a.dp(2),0,a.dp(2));return lp;}
    TextView controlLabel(String text){TextView label=a.text(text,16,MainActivity.INK);label.setGravity(Gravity.CENTER_VERTICAL);LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(a.dp(210),-2);lp.setMargins(0,0,a.dp(16),0);label.setLayoutParams(lp);return label;}
    LinearLayout controls(LinearLayout parent){
        HorizontalScrollView scroll=new HorizontalScrollView(a);scroll.setHorizontalScrollBarEnabled(false);scroll.setClipToPadding(false);
        LinearLayout row=a.row();row.setGravity(Gravity.CENTER_VERTICAL);row.setPadding(0,a.dp(4),0,a.dp(4));scroll.addView(row);parent.addView(scroll);return row;
    }
    /** Tab button. The selected tab is red and keeps its "✓ " prefix, which device tests and the spacing audit look for. */
    Button tab(String label,boolean selected,Runnable action){Button b=a.button((selected?"✓ ":"")+label,action);a.style.button(b,selected);return b;}
    void title(String title,String subtitle){a.heading(title,subtitle);}
    void home(){
        shell("home");
        if(!a.filter.isEmpty()){browse(a.filter.equals("movie")?CatalogRepository.films():CatalogRepository.series());return;}
        billboard=new Billboard(a,this);
        List<JSONObject> saved=Net.objects(store.array("saved")),history=Net.objects(store.array("history"));
        JSONObject featured=!history.isEmpty()?history.get(0):!saved.isEmpty()?saved.get(0):a.openFilms().get(0);
        List<String> hidden=store.strings("hiddenRows",Collections.emptyList()),rows=homeRows();
        // With nothing watched or saved yet, the hero shows the UK's No. 1 show once the charts load.
        boolean charts=featured.has("_direct")&&rows.contains("Top 10 in the UK")&&!hidden.contains("Top 10 in the UK");
        JSONObject first=charts?placeholder("What the UK is watching","Loading the latest charts from Netflix, BBC iPlayer, Disney+ and more…"):featured;
        billboard.featured(first,first.optBoolean("_placeholder")?"TRENDING IN THE UK":"TONIGHT, ON KMAY");
        for(String row:rows){
            if(hidden.contains(row))continue;
            switch(row){
                case "Continue watching":if(!history.isEmpty())rail(row,history,true);break;
                case "Top 10 in the UK":catalogRow(CatalogRepository.topTen("series"),"Top 10 shows in the UK on Netflix",charts?TOP_SHOW:null,true,featured);break;
                case "My list":if(!saved.isEmpty())rail(row,saved,false);break;
                case "Films":catalogRow(CatalogRepository.films(),"Films for tonight",featured.has("_direct")&&!charts);break;
                case "Series":catalogRow(CatalogRepository.series(),"Your next series",false);break;
                case "Open films":rail("Open films",a.openFilms(),false);break;
                case "Add-on catalogues":for(CatalogRepository.Catalog c:CatalogRepository.addons(store))catalogRow(c,c.name,false);break;
            }
        }
        a.body.addView(a.button("Customize Home",this::customize));
    }
    /** Saved Home order, plus any rows added since it was saved, at their default position. */
    List<String> homeRows(){
        List<String> rows=new ArrayList<>(store.strings("homeRows",HOME_ROWS));
        for(int i=0;i<HOME_ROWS.size();i++)if(!rows.contains(HOME_ROWS.get(i)))rows.add(Math.min(i,rows.size()),HOME_ROWS.get(i));
        return rows;
    }
    /** Hero content while charts load or when they can't; it has no actions. */
    static JSONObject placeholder(String name,String description){
        try{return new JSONObject().put("name",name).put("description",description).put("_placeholder",true);}catch(JSONException e){throw new IllegalStateException(e);}
    }
    /** Discovery: the UK's Netflix Top 10 and what's trending on each service. The lists come from the charts add-on. */
    void discover(){
        shell("discover");
        billboard=new Billboard(a,this);
        billboard.featured(placeholder("What the UK is watching","Loading the latest charts from Netflix, BBC iPlayer, Disney+ and more…"),"TRENDING IN THE UK");
        JSONObject unavailable=placeholder("Charts are unavailable","The trending lists could not be loaded. Check the connection, then choose Retry below.");
        catalogRow(CatalogRepository.topTen("series"),"Top 10 shows in the UK on Netflix",TOP_SHOW,true,unavailable);
        catalogRow(CatalogRepository.topTen("movie"),"Top 10 films in the UK on Netflix",null,true,null);
        for(String[] s:CatalogRepository.SERVICES)trendingRow("Trending on "+s[1],CatalogRepository.trending(s[0],"series",s[1]),CatalogRepository.trending(s[0],"movie",s[1]));
    }
    /** One row from several lists (a service's shows and films), taking from each in turn. */
    void trendingRow(String heading,CatalogRepository.Catalog... lists){
        LinearLayout section=a.column();a.body.addView(section);section.addView(rowTitle(heading));
        TextView status=a.text("Loading titles…",14,MainActivity.MUTED);section.addView(status);int generation=a.generation;
        List<List<JSONObject>> loaded=new ArrayList<>(Collections.nCopies(lists.length,(List<JSONObject>)null));int[] pending={lists.length};String[] failure={null};
        for(int i=0;i<lists.length;i++){int index=i;load(lists[i],"",0,(items,error)->{
            if(generation!=a.generation)return;
            loaded.set(index,items);if(error!=null)failure[0]=error;if(--pending[0]>0)return;
            section.removeView(status);List<JSONObject> merged=CatalogRepository.interleave(loaded,40);
            if(merged.isEmpty()){section.addView(a.text(failure[0]!=null?failure[0]:"No titles available.",14,MainActivity.MUTED));if(failure[0]!=null)section.addView(a.button("Retry "+heading,this::reload));return;}
            cards(section,merged,false,false);
        });}
    }
    /** The title-details hero: artwork (and, after three seconds, the trailer) behind the title and its actions. */
    void hero(FrameLayout frame,JSONObject item){
        backdrop(frame,item,370);
        LinearLayout copy=a.column();copy.setPadding(a.dp(32),a.dp(40),a.dp(10),a.dp(18));
        int available=(int)(a.getResources().getDisplayMetrics().widthPixels/a.getResources().getDisplayMetrics().density)-(a.prefs.getBoolean("sidebarCompact",false)?76:168)-56;
        FrameLayout.LayoutParams cp=new FrameLayout.LayoutParams(a.dp(Math.min(460,Math.max(290,(int)(available*.62f)))),-2,Gravity.CENTER_VERTICAL);frame.addView(copy,cp);
        copy.addView(eyebrow(item.optString("type").equals("series")?"SERIES":"FILM"));
        TextView name=a.text(item.optString("name","Untitled"),46,MainActivity.INK);name.setTypeface(Typeface.create("sans-serif-condensed",Typeface.BOLD));name.setLetterSpacing(-.01f);name.setMaxLines(2);name.setEllipsize(android.text.TextUtils.TruncateAt.END);copy.addView(name);
        TextView meta=a.text(metadata(item),12,TvStyle.META);meta.setPadding(0,a.dp(8),0,a.dp(10));copy.addView(meta);
        String description=item.optString("description","Details are loading...");
        TextView summary=a.text(description,13,MainActivity.MUTED);summary.setMaxLines(2);summary.setEllipsize(android.text.TextUtils.TruncateAt.END);summary.setLineSpacing(a.dp(3),1);copy.addView(summary,new LinearLayout.LayoutParams(-1,-2));
        LinearLayout actions=controls(copy);actions.setPadding(0,a.dp(13),0,0);
        JSONObject resume=store.resume(item);Button play=a.button(resume!=null?"Resume":"Play",()->start(item,true,true));a.style.button(play,true);play.setCompoundDrawables(a.style.icon("Play",MainActivity.INK),null,null,null);play.setCompoundDrawablePadding(a.dp(10));actions.addView(play);
        Button save=a.button(a.isSaved(item)?"Saved":"+ My list",()->{});save.setOnClickListener(v->{a.toggleSaved(item);save.setText(a.isSaved(item)?"Saved":"+ My list");});a.style.overlay(save);actions.addView(save);
        Button more=a.button("More options",()->detailActions(item));a.style.overlay(more);actions.addView(more);
    }
    /** Full-bleed artwork that fades into the page, for heroes and the source comparison. */
    void backdrop(FrameLayout frame,JSONObject item,int height){
        // Full-bleed: the artwork runs under the body padding to the sidebar, the top and the right edge.
        LinearLayout.LayoutParams bleed=(LinearLayout.LayoutParams)frame.getLayoutParams();bleed.height=a.dp(height);bleed.setMargins(-a.dp(26),-a.dp(26),-a.dp(30),0);frame.setLayoutParams(bleed);
        frame.removeAllViews();frame.setMinimumHeight(0);frame.setBackgroundColor(MainActivity.BG);
        ImageView art=new ImageView(a);art.setScaleType(ImageView.ScaleType.CENTER_CROP);frame.addView(art,new FrameLayout.LayoutParams(-1,-1));
        String artwork=item.optString("background","");if(artwork.isEmpty())artwork=item.optString("poster");
        Glide.with(a).load(artwork).placeholder(a.shape(TvStyle.PLACEHOLDER,0)).error(a.shape(TvStyle.PLACEHOLDER,0)).into(art);
        int bg=MainActivity.BG;
        View shade=new View(a);shade.setBackground(new GradientDrawable(GradientDrawable.Orientation.LEFT_RIGHT,new int[]{bg,TvStyle.alpha(bg,.92f),TvStyle.alpha(bg,.45f),TvStyle.alpha(bg,0)}));frame.addView(shade,new FrameLayout.LayoutParams(-1,-1));
        View top=new View(a);top.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,new int[]{TvStyle.alpha(bg,.7f),TvStyle.alpha(bg,0)}));frame.addView(top,new FrameLayout.LayoutParams(-1,a.dp(70),Gravity.TOP));
        View fade=new View(a);fade.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,new int[]{TvStyle.alpha(bg,0),bg}));frame.addView(fade,new FrameLayout.LayoutParams(-1,a.dp(150),Gravity.BOTTOM));
    }
    /** Small caps line with the K mark, above a hero title. */
    TextView eyebrow(String text){
        TextView eyebrow=a.text(text,11,MainActivity.MUTED);a.style.label(eyebrow);eyebrow.setTextSize(11);eyebrow.setLetterSpacing(.2f);eyebrow.setPadding(0,0,0,a.dp(10));
        android.graphics.drawable.Drawable mark=a.getDrawable(R.drawable.kmay_mark);int markHeight=a.dp(14);mark.setBounds(0,0,markHeight*mark.getIntrinsicWidth()/mark.getIntrinsicHeight(),markHeight);
        eyebrow.setCompoundDrawables(mark,null,null,null);eyebrow.setCompoundDrawablePadding(a.dp(8));eyebrow.setGravity(Gravity.CENTER_VERTICAL);return eyebrow;
    }
    String metadata(JSONObject item){
        List<String> parts=new ArrayList<>();String year=item.optString("year",item.optString("releaseInfo"));if(!year.isEmpty())parts.add(year);
        if(!item.optString("runtime").isEmpty())parts.add(item.optString("runtime"));
        if(!item.optString("imdbRating").isEmpty())parts.add("★ "+item.optString("imdbRating"));
        return String.join("   ·   ",parts);
    }
    void open(JSONObject item){capture();a.searchOrigin=false;a.details(item);}
    /** Back in the app: the trailer for whatever has focus starts again. */
    void resumePreview(){
        if(billboard!=null&&billboard.active())billboard.refocus(a.getCurrentFocus());
        else if(detailHero!=null&&detailHero.isAttachedToWindow()&&a.selected!=null&&scroller.getScrollY()<detailHero.getHeight()/2)a.trailer.attach(detailHero,1,a.selected);
    }
    void playFeatured(JSONObject item){
        capture();a.searchOrigin=false;
        if(item.has("_direct")){start(item,true,true);return;}
        int generation=a.generation;a.toast("Loading playback details…");
        a.jobs.execute(()->{try{JSONObject full=a.searchMetadata(item);a.runOnUiThread(()->{if(generation==a.generation)start(full,true,true);});}
            catch(Exception e){a.runOnUiThread(()->{if(generation==a.generation){a.toast(Net.message(e));open(item);}});}});
    }
    void catalogRow(CatalogRepository.Catalog cat,String heading,boolean feature){catalogRow(cat,heading,feature?"TONIGHT, ON KMAY":null,false,null);}
    /** featureEyebrow: put the first title in the hero with this eyebrow; fallback: hero to show if the row can't load.
     *  ranked rows show the first ten titles with their chart position. */
    void catalogRow(CatalogRepository.Catalog cat,String heading,String featureEyebrow,boolean ranked,JSONObject fallback){
        LinearLayout section=a.column();a.body.addView(section);section.addView(rowTitle(heading));
        TextView status=a.text("Loading titles…",14,MainActivity.MUTED);section.addView(status);int generation=a.generation;
        load(cat,"",0,(items,error)->{
            if(generation!=a.generation)return;section.removeView(status);
            // The billboard updates in place, so only its focused buttons must not be swapped out.
            boolean heroFree=featureEyebrow!=null&&billboard!=null&&!billboard.actionsFocused();
            if(error!=null||items.isEmpty()){
                section.addView(a.text(error!=null?error:"No titles available.",14,MainActivity.MUTED));
                if(error!=null)section.addView(a.button("Retry "+cat.name,this::reload));
                if(heroFree&&fallback!=null)billboard.featured(fallback,"TRENDING IN THE UK");
                return;
            }
            cards(section,ranked?items.subList(0,Math.min(10,items.size())):items,false,false,ranked);
            if(heroFree)billboard.featured(items.get(0),featureEyebrow);
        });
    }
    void reload(){if(a.page.equals("discover"))discover();else a.home();}
    interface Loaded {void done(List<JSONObject> items,String error);}
    void load(CatalogRepository.Catalog cat,String genre,int offset,Loaded result){
        String url=cat.url("",genre,offset);List<JSONObject> cached=cache.get(url);
        if(cached!=null&&System.currentTimeMillis()-cachedAt.getOrDefault(url,0L)<CACHE_MS){result.done(new ArrayList<>(cached),null);return;}
        a.jobs.execute(()->{try{List<JSONObject> items=CatalogRepository.load(cat,"",genre,offset);a.runOnUiThread(()->{cache.put(url,items);cachedAt.put(url,System.currentTimeMillis());result.done(items,null);});}
            // An older copy beats an error when a refresh fails.
            catch(Exception e){a.runOnUiThread(()->{if(cached!=null)result.done(new ArrayList<>(cached),null);else result.done(Collections.emptyList(),Net.message(e));});}});
    }
    void catalog(CatalogRepository.Catalog cat){origin=null;a.filter=cat.type;activeCatalog=cat;shell("catalog");browse(cat);}
    void browse(CatalogRepository.Catalog cat){
        activeCatalog=cat;title(cat.name,browse?"Browse your catalogue. Filters and sorting apply to loaded titles.":"Recommended by your catalogue.");
        LinearLayout tabs=controls(a.body);
        tabs.addView(tab("Recommended",!browse,()->{browse=false;catalog(cat);}));
        tabs.addView(tab("Browse",browse,()->{browse=true;catalog(cat);}));
        if(!browse){catalogRow(cat,"Popular now",false);return;}
        LinearLayout filters=controls(a.body);
        filters.addView(a.button(a.genre.isEmpty()?"All genres":a.genre,()->choose("Genre",new String[]{"All genres","Action","Adventure","Animation","Comedy","Crime","Documentary","Drama","Family","Fantasy","Horror","Romance","Science Fiction","Thriller"},i->{a.genre=i.equals("All genres")?"":i;catalog(cat);})));
        filters.addView(a.button("Sort: "+sort,()->choose("Sort loaded titles",new String[]{"Recommended","Title","Year","Rating"},s->{sort=s;catalog(cat);})));
        filters.addView(a.button("Watched: "+watchFilter,()->choose("Watch status",new String[]{"All","Watched","Unwatched"},s->{watchFilter=s;catalog(cat);})));
        LinearLayout results=a.column();a.body.addView(results);
        TextView status=a.text("Loading titles…",14,MainActivity.MUTED);a.body.addView(status);
        Button more=a.button("Load more",()->{});a.body.addView(more);more.setVisibility(View.GONE);
        List<JSONObject> loaded=new ArrayList<>();int[] offset={0};int generation=a.generation;
        Runnable fetch=new Runnable(){public void run(){more.setEnabled(false);status.setText("Loading titles…");
            load(cat,a.genre,offset[0],(items,error)->{if(generation!=a.generation)return;
                if(error!=null){status.setText(error);more.setText("Retry");more.setVisibility(View.VISIBLE);more.setEnabled(true);return;}
                Set<String> ids=new HashSet<>();for(JSONObject m:loaded)ids.add(LibraryStore.key(m));int before=loaded.size();
                for(JSONObject m:items)if(ids.add(LibraryStore.key(m)))loaded.add(m);offset[0]+=items.size();
                List<JSONObject> shown=filtered(loaded);results.removeAllViews();cards(results,shown,false,true);status.setText(shown.size()+" shown · "+loaded.size()+" loaded");
                more.setText("Load more");more.setEnabled(true);more.setVisibility(cat.skip&&items.size()>=100&&loaded.size()>before?View.VISIBLE:View.GONE);
            });}};
        more.setOnClickListener(v->fetch.run());fetch.run();
    }
    List<JSONObject> filtered(List<JSONObject> input){
        List<JSONObject> result=new ArrayList<>();for(JSONObject m:input){
            boolean watched=store.watched(m.optString("id"));
            if(watchFilter.equals("Watched")&&!watched||watchFilter.equals("Unwatched")&&watched)continue;
            if(activeCatalog!=null&&!activeCatalog.base.equals(Net.CATALOG)&&!a.genre.isEmpty()&&!m.optString("genres").toLowerCase(Locale.ROOT).contains(a.genre.toLowerCase(Locale.ROOT)))continue;
            result.add(m);
        }
        if(sort.equals("Title"))result.sort(Comparator.comparing(m->m.optString("name").toLowerCase(Locale.ROOT)));
        if(sort.equals("Year"))result.sort(Comparator.comparing((JSONObject m)->m.optString("year",m.optString("releaseInfo"))).reversed());
        if(sort.equals("Rating"))result.sort(Comparator.comparingDouble((JSONObject m)->m.optDouble("imdbRating",0)).reversed());
        return result;
    }
    void rail(String name,List<JSONObject> items,boolean resume){LinearLayout section=a.column();section.setPadding(0,0,0,0);a.body.addView(section);section.addView(rowTitle(name));cards(section,items,resume,false);if(name.equals("My list")&&!items.isEmpty())((Posters)rails.get(rails.size()-1).getAdapter()).localKey="saved";}
    void cards(LinearLayout parent,List<JSONObject> items,boolean resume,boolean grid){cards(parent,items,resume,grid,false);}
    void cards(LinearLayout parent,List<JSONObject> items,boolean resume,boolean grid,boolean ranked){
        if(items.isEmpty()){parent.addView(a.text("Nothing here yet.",15,MainActivity.MUTED));return;}
        RecyclerView list=new RecyclerView(a);list.setItemAnimator(null);list.setNestedScrollingEnabled(false);list.setClipToPadding(false);list.setPadding(a.dp(6),a.dp(14),a.dp(6),a.dp(14));
        int columns=Math.max(3,(int)((a.getResources().getDisplayMetrics().widthPixels/a.getResources().getDisplayMetrics().density-230)/138));
        list.setLayoutManager(grid?new GridLayoutManager(a,columns):new LinearLayoutManager(a,RecyclerView.HORIZONTAL,false));
        // Under a billboard the titles show in the billboard, so tiles are artwork only, as on Netflix.
        boolean bare=billboard!=null&&!grid;
        list.setAdapter(new Posters(items,resume,grid,ranked,bare));rails.add(list);
        parent.addView(list,new LinearLayout.LayoutParams(-1,grid?-2:a.dp(railHeight(resume,bare))));
    }
    static int cardHeight(boolean resume,boolean bare){return bare?(resume?143:175):(resume?211:236);}
    int railHeight(boolean resume,boolean bare){return cardHeight(resume,bare)+(bare?33:32);}
    /** Row heading; tighter under a billboard, where one row and a peek of the next share the screen. */
    TextView rowTitle(String heading){TextView t=a.sectionTitle(heading);if(billboard!=null)t.setPadding(0,a.dp(10),0,a.dp(6));return t;}
    final class Posters extends RecyclerView.Adapter<Poster> {
        final List<JSONObject> items;final boolean resume,grid,ranked,bare;String localKey;
        Posters(List<JSONObject> items,boolean resume,boolean grid,boolean ranked,boolean bare){this.items=new ArrayList<>(items);this.resume=resume;this.grid=grid;this.ranked=ranked;this.bare=bare;localKey=resume?"history":a.page.equals("library")?(collection.isEmpty()?"saved":"collection:"+collection):"";}
        public Poster onCreateViewHolder(ViewGroup parent,int type){
            LinearLayout card=a.column();card.setPadding(a.dp(4),a.dp(4),a.dp(4),a.dp(4));card.setFocusable(true);card.setClickable(true);
            RecyclerView.LayoutParams lp=new RecyclerView.LayoutParams(grid?-1:a.dp(resume?248:138),a.dp(cardHeight(resume,bare)));lp.setMargins(a.dp(3),0,a.dp(9),a.dp(5));card.setLayoutParams(lp);
            ImageView image=new ImageView(a);image.setScaleType(ImageView.ScaleType.CENTER_CROP);card.addView(image,new LinearLayout.LayoutParams(-1,a.dp(resume?132:164)));
            TextView rank=null;
            if(ranked){
                // Chart position over the poster's lower-left corner; the negative margin keeps the card height unchanged.
                rank=a.text("",50,MainActivity.INK);rank.setTypeface(Typeface.create("sans-serif-condensed",Typeface.BOLD));rank.setPadding(0,0,0,0);rank.setGravity(Gravity.BOTTOM);rank.setShadowLayer(a.dp(8),0,a.dp(2),0xe6000000);
                LinearLayout.LayoutParams rp=new LinearLayout.LayoutParams(-2,a.dp(60));rp.setMargins(a.dp(8),-a.dp(62),0,a.dp(2));card.addView(rank,rp);
            }
            TextView title=a.text("",13,MainActivity.INK);title.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));title.setMinLines(2);title.setMaxLines(2);title.setEllipsize(android.text.TextUtils.TruncateAt.END);card.addView(title);a.style.poster(card,image,title);
            TextView info=a.text("",10,MainActivity.MUTED);info.setMaxLines(1);info.setEllipsize(android.text.TextUtils.TruncateAt.END);card.addView(info);
            if(bare){title.setVisibility(View.GONE);info.setVisibility(View.GONE);}
            ProgressBar progress=new ProgressBar(a,null,android.R.attr.progressBarStyleHorizontal);progress.setProgressTintList(ColorStateList.valueOf(MainActivity.ACCENT));progress.setProgressBackgroundTintList(ColorStateList.valueOf(0x40ffffff));card.addView(progress,new LinearLayout.LayoutParams(-1,a.dp(3)));
            return new Poster(card,image,rank,title,info,progress);
        }
        public void onBindViewHolder(Poster h,int position){
            JSONObject m=items.get(position);String id=resume?m.optString("_videoId",m.optString("id")):m.optString("id");
            h.title.setText(m.optString("name","Untitled"));h.info.setText((store.watched(id)?"✓ Watched · ":"")+(resume?m.optString("_videoLabel","Resume"):m.optString("year",m.optString("releaseInfo"))+(m.optString("imdbRating").isEmpty()?"":" · ★ "+m.optString("imdbRating"))));
            Glide.with(a).load((resume?m.optString("background",m.optString("poster")):m.optString("poster"))).placeholder(a.shape(TvStyle.PLACEHOLDER,0)).error(a.shape(TvStyle.PLACEHOLDER,0)).into(h.image);
            long duration=a.prefs.getLong("duration:"+id,0),positionMs=a.prefs.getLong("position:"+id,0);h.progress.setVisibility(duration>0&&positionMs>0?View.VISIBLE:View.INVISIBLE);h.progress.setProgress(duration>0?(int)(100*positionMs/duration):0);
            if(h.rank!=null)h.rank.setText(String.valueOf(position+1));
            h.itemView.setContentDescription((ranked?(position+1)+". ":"")+m.optString("name"));h.itemView.setOnClickListener(v->{if(resume){capture();start(m,true,true);}else open(m);});
            h.itemView.setOnLongClickListener(v->{itemMenu(m,resume);return true;});
            h.itemView.setOnKeyListener((v,key,event)->{if(key==KeyEvent.KEYCODE_MENU&&event.getAction()==KeyEvent.ACTION_DOWN){itemMenu(m,resume);return true;}return false;});
        }
        public void onViewRecycled(Poster h){Glide.with(a).clear(h.image);}
        public int getItemCount(){return items.size();}
    }
    static final class Poster extends RecyclerView.ViewHolder {
        final ImageView image;final TextView rank,title,info;final ProgressBar progress;
        Poster(View v,ImageView image,TextView rank,TextView title,TextView info,ProgressBar progress){super(v);this.image=image;this.rank=rank;this.title=title;this.info=info;this.progress=progress;}
    }
    void start(JSONObject m,boolean resume,boolean auto){
        a.selected=m;JSONObject history=resume?store.resume(m):null;
        if(history!=null){a.videoId=history.optString("_videoId",m.optString("id"));a.videoLabel=history.optString("_videoLabel",m.optString("name"));}
        else if(m.optString("type").equals("series")){
            List<JSONObject> episodes=Net.objects(m.optJSONArray("videos"));episodes.sort(Comparator.comparingInt((JSONObject e)->e.optInt("season",1)).thenComparingInt(e->e.optInt("episode",1)));
            JSONObject first=null;for(JSONObject ep:episodes)if(ep.optInt("season",1)>0&&!store.watched(LibraryStore.episodeId(m,ep))){first=ep;break;}
            if(first==null&&!episodes.isEmpty())first=episodes.get(0);
            if(first==null){a.manualEpisode(m);return;}a.videoId=LibraryStore.episodeId(m,first);a.videoLabel=episodeLabel(first);
        }else{a.videoId=m.optString("id");a.videoLabel=m.optString("name");}
        if(!resume)a.prefs.edit().putLong("position:"+a.videoId,0).apply();a.sources(auto);
    }
    String episodeLabel(JSONObject ep){return "S"+ep.optInt("season",1)+" · E"+ep.optInt("episode",1)+"   "+ep.optString("title",ep.optString("name","Episode"));}
    void details(JSONObject m,boolean loading){
        String focus=a.page.equals("details")&&a.getCurrentFocus() instanceof TextView?((TextView)a.getCurrentFocus()).getText().toString():"";
        shell("details");
        FrameLayout banner=new FrameLayout(a);a.body.addView(banner,new LinearLayout.LayoutParams(-1,-2));hero(banner,m);
        // The trailer plays behind the hero (index 1: over the artwork, under the shades) until it scrolls mostly away.
        detailHero=banner;a.trailer.attach(banner,1,m);
        scroller.setOnScrollChangeListener((v,x,y,oldX,oldY)->{boolean shown=y<banner.getHeight()/2;if(shown==oldY<banner.getHeight()/2)return;if(shown)a.trailer.attach(banner,1,m);else a.trailer.stop();});
        LinearLayout actions=controls(a.body);
        Button synopsis=a.button("Read synopsis",()->new AlertDialog.Builder(a).setTitle(m.optString("name")).setMessage(m.optString("description","No synopsis available.")).setPositiveButton("Close",null).show());a.style.secondary(synopsis);actions.addView(synopsis);
        JSONArray genres=m.optJSONArray("genres");if(genres!=null)a.body.addView(a.text(join(genres),13,MainActivity.ACCENT));
        JSONArray cast=m.optJSONArray("cast");if(cast!=null&&cast.length()>0){a.body.addView(a.sectionTitle("Cast"));TextView names=a.text(join(cast),14,MainActivity.MUTED);names.setMaxLines(3);a.body.addView(names);}
        if(m.optString("type").equals("series")){
            List<JSONObject> episodes=Net.objects(m.optJSONArray("videos"));
            if(episodes.isEmpty()){
                a.body.addView(a.text(loading?"Loading episodes…":"No episode listing available.",15,MainActivity.MUTED));
                if(!loading)a.body.addView(a.button("Enter season / episode",()->a.manualEpisode(m)));
            }else{
                TreeMap<Integer,List<JSONObject>> groups=new TreeMap<>();for(JSONObject ep:episodes)groups.computeIfAbsent(ep.optInt("season",1),k->new ArrayList<>()).add(ep);
                int initial=groups.containsKey(1)?1:groups.firstKey();JSONObject resume=store.resume(m);
                if(resume!=null)for(JSONObject ep:episodes)if(LibraryStore.episodeId(m,ep).equals(resume.optString("_videoId")))initial=ep.optInt("season",1);
                int season=seasons.getOrDefault(LibraryStore.key(m),initial);if(!groups.containsKey(season))season=initial;
                LinearLayout tabs=controls(a.body),list=a.column();a.body.addView(list);
                for(Integer s:groups.keySet())tabs.addView(tab(s==0?"Specials":"Season "+s,s==season,()->{
                    seasons.put(LibraryStore.key(m),s);episodes(list,groups.get(s),m);
                    String selectedLabel=s==0?"Specials":"Season "+s;
                    for(int i=0;i<tabs.getChildCount();i++){
                        Button b=(Button)tabs.getChildAt(i);
                        String label=b.getText().toString().replace("✓ ","");
                        b.setText((label.equals(selectedLabel)?"✓ ":"")+label);a.style.button(b,label.equals(selectedLabel));
                    }
                }));
                episodes(list,groups.get(season),m);
            }
        }
        if(loading&&!m.has("_direct")){
            // Keep metadata refresh from accidentally starting an incomplete series or provider ID.
            for(int i=0;i<actions.getChildCount();i++)actions.getChildAt(i).setEnabled(false);
            enableButtons(banner,false);
        }
        if(!focus.isEmpty())restoreTextFocus(a.root,focus);
    }
    void detailActions(JSONObject m){
        List<String> actions=new ArrayList<>(Arrays.asList("Play from beginning","Choose source","Add to collection",store.watched(m.optString("id"))?"Mark unwatched":"Mark watched"));
        if(store.resume(m)!=null)actions.add("Remove from Continue watching");
        choose(m.optString("name"),actions.toArray(new String[0]),choice->{
            switch(choice){
                case "Play from beginning":start(m,false,true);break;
                case "Choose source":start(m,true,false);break;
                case "Add to collection":collectionsFor(m);break;
                case "Mark watched":mark(m,true);details(m,false);break;
                case "Mark unwatched":mark(m,false);details(m,false);break;
                case "Remove from Continue watching":store.removeHistory(m);details(m,false);break;
            }
        });
    }
    boolean restoreTextFocus(View view,String label){
        if(view instanceof TextView&&view.isFocusable()&&((TextView)view).getText().toString().equals(label)){view.requestFocus();return true;}
        if(view instanceof ViewGroup)for(int i=0;i<((ViewGroup)view).getChildCount();i++)if(restoreTextFocus(((ViewGroup)view).getChildAt(i),label))return true;
        return false;
    }
    void enableButtons(View view,boolean enabled){if(view instanceof Button)view.setEnabled(enabled);if(view instanceof ViewGroup)for(int i=0;i<((ViewGroup)view).getChildCount();i++)enableButtons(((ViewGroup)view).getChildAt(i),enabled);}
    String join(JSONArray array){List<String> values=new ArrayList<>();for(int i=0;i<array.length();i++)values.add(array.optString(i));return String.join(" · ",values);}
    void episodes(LinearLayout list,List<JSONObject> episodes,JSONObject m){
        list.removeAllViews();episodes.sort(Comparator.comparingInt(e->e.optInt("episode",1)));
        for(JSONObject ep:episodes){
            String id=LibraryStore.episodeId(m,ep),label=episodeLabel(ep);LinearLayout card=a.row();card.setFocusable(true);card.setClickable(true);card.setBackground(a.focusBg());card.setPadding(a.dp(8),a.dp(8),a.dp(12),a.dp(8));
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.setMargins(0,a.dp(6),0,0);card.setMinimumHeight(a.dp(120));list.addView(card,lp);
            ImageView image=new ImageView(a);image.setScaleType(ImageView.ScaleType.CENTER_CROP);card.addView(image,new LinearLayout.LayoutParams(a.dp(144),a.dp(88)));image.setBackground(a.shape(TvStyle.PLACEHOLDER,0));image.setClipToOutline(true);Glide.with(a).load(ep.optString("thumbnail",m.optString("background"))).error(a.shape(TvStyle.PLACEHOLDER,0)).into(image);
            LinearLayout copy=a.column();copy.setPadding(a.dp(14),0,0,0);card.addView(copy,new LinearLayout.LayoutParams(0,-2,1));
            TextView title=a.text((store.watched(id)?"✓ ":"")+label,15,MainActivity.INK);title.setMaxLines(1);title.setEllipsize(android.text.TextUtils.TruncateAt.END);copy.addView(title);
            TextView description=a.text(ep.optString("overview",ep.optString("description","")),12,MainActivity.MUTED);description.setMaxLines(2);copy.addView(description);
            long position=a.prefs.getLong("position:"+id,0),duration=a.prefs.getLong("duration:"+id,0);
            if(position>0)copy.addView(a.text("Resume at "+position/60000+" min"+(duration>0?" / "+duration/60000+" min":""),11,MainActivity.ACCENT));
            card.setContentDescription(label);card.setOnClickListener(v->{a.selected=m;a.videoId=id;a.videoLabel=label;a.sources(true);});
            Runnable menu=()->choose(label,new String[]{"Play","Play from beginning",store.watched(id)?"Mark unwatched":"Mark watched","Choose source"},choice->{
                if(choice.startsWith("Mark")){store.watched(id,!store.watched(id));episodes(list,episodes,m);return;}
                a.selected=m;a.videoId=id;a.videoLabel=label;if(choice.equals("Play from beginning"))a.prefs.edit().putLong("position:"+id,0).apply();a.sources(!choice.equals("Choose source"));
            });
            card.setOnLongClickListener(v->{menu.run();return true;});card.setOnKeyListener((v,key,event)->{if(key==KeyEvent.KEYCODE_MENU&&event.getAction()==0){menu.run();return true;}return false;});
        }
    }
    void mark(JSONObject m,boolean watched){
        store.watched(m.optString("id"),watched);for(JSONObject ep:Net.objects(m.optJSONArray("videos")))store.watched(LibraryStore.episodeId(m,ep),watched);store.removeHistory(m);
    }
    void itemMenu(JSONObject m,boolean resume){
        List<String> actions=new ArrayList<>(Arrays.asList("View details",a.isSaved(m)?"Remove from My list":"Add to My list","Add to collection",store.watched(m.optString("id"))?"Mark unwatched":"Mark watched"));
        if(resume)actions.add("Remove from Continue watching");if(!collection.isEmpty()&&a.page.equals("library"))actions.add("Remove from collection");
        choose(m.optString("name"),actions.toArray(new String[0]),action->{
            switch(action){
                case "View details":open(m);return;
                case "Add to collection":collectionsFor(m);return;
                case "Remove from Continue watching":store.removeHistory(m);break;
                case "Remove from collection":store.toggle("collection:"+collection,m);break;
                case "Mark watched":mark(m,true);break;
                case "Mark unwatched":mark(m,false);break;
                default:a.toggleSaved(m);
            }
            if(a.page.equals("library"))library();else a.home();
        });
    }
    void library(){
        shell("library");title("My list","Good stories, saved for later.");
        LinearLayout tabs=controls(a.body);tabs.addView(tab("Watchlist",collection.isEmpty(),()->{collection="";library();}));
        List<String> names=store.strings("collections",Collections.emptyList());if(!names.contains(collection))collection="";
        for(String name:names)tabs.addView(tab(name,collection.equals(name),()->{collection=name;library();}));
        tabs.addView(a.button("+ New collection",()->nameDialog("New collection","",name->{if(names.contains(name)){a.toast("That collection already exists.");return;}names.add(name);store.putStrings("collections",names);collection=name;library();})));
        if(!collection.isEmpty()){
            LinearLayout edit=controls(a.body);edit.addView(a.button("Rename collection",()->{String previous=collection;nameDialog("Rename collection",previous,name->{
                if(names.contains(name)&&!name.equals(previous)){a.toast("That collection already exists.");return;}
                if(!name.equals(previous)){names.set(names.indexOf(previous),name);store.put("collection:"+name,store.array("collection:"+previous));a.prefs.edit().remove("collection:"+previous).apply();store.putStrings("collections",names);collection=name;}library();
            });}));
            edit.addView(a.button("Delete collection",()->confirm("Delete "+collection+"?","The titles remain in your catalogue and watchlist.",()->{names.remove(collection);a.prefs.edit().remove("collection:"+collection).apply();store.putStrings("collections",names);collection="";library();})));
        }
        List<JSONObject> items=Net.objects(store.array(collection.isEmpty()?"saved":"collection:"+collection));
        if(items.isEmpty())a.body.addView(a.text("Open a title to save it or add it to a collection.",16,MainActivity.MUTED));else cards(a.body,items,false,true);
        List<JSONObject> history=Net.objects(store.array("history"));if(!history.isEmpty())rail("Continue watching",history,true);
    }
    void collectionsFor(JSONObject item){
        List<String> names=store.strings("collections",Collections.emptyList());List<String> choices=new ArrayList<>();
        for(String name:names)choices.add((store.contains("collection:"+name,item)?"✓ ":"+ ")+name);choices.add("New collection");
        new AlertDialog.Builder(a).setTitle("Collections").setItems(choices.toArray(new String[0]),(d,index)->{
            if(index<names.size()){String name=names.get(index);store.toggle("collection:"+name,item);a.toast(store.contains("collection:"+name,item)?"Added to "+name:"Removed from "+name);}
            else nameDialog("New collection","",name->{if(!names.contains(name)){names.add(name);store.putStrings("collections",names);}if(!store.contains("collection:"+name,item))store.toggle("collection:"+name,item);a.toast("Added to "+name);});
        }).setNegativeButton("Close",null).show();
    }
    interface Choice {void accept(String value);}
    void choose(String title,String[] options,Choice action){new AlertDialog.Builder(a).setTitle(title).setItems(options,(d,i)->action.accept(options[i])).setNegativeButton("Cancel",null).show();}
    void nameDialog(String title,String initial,Choice action){
        EditText input=new EditText(a);input.setSingleLine();input.setText(initial);input.setSelectAllOnFocus(true);
        AlertDialog dialog=new AlertDialog.Builder(a).setTitle(title).setView(a.dialogForm(input)).setPositiveButton("Save",null).setNegativeButton("Cancel",null).create();dialog.show();
        dialog.getButton(-1).setOnClickListener(v->{String value=input.getText().toString().trim();if(value.isEmpty()||value.length()>48){input.setError("Use 1 to 48 characters.");return;}dialog.dismiss();action.accept(value);});
    }
    void confirm(String title,String message,Runnable action){new AlertDialog.Builder(a).setTitle(title).setMessage(message).setPositiveButton("Confirm",(d,w)->action.run()).setNegativeButton("Cancel",null).show();}
    void customize(){
        shell("customize");title("Your Home","Choose what appears, and in what order.");
        List<String> order=homeRows(),hidden=store.strings("hiddenRows",Collections.emptyList());
        for(String name:order){LinearLayout line=controls(a.body);line.addView(controlLabel(name));
            line.addView(a.button(hidden.contains(name)?"Show":"Hide",()->{if(!hidden.remove(name))hidden.add(name);store.putStrings("hiddenRows",hidden);customize();}));
            line.addView(a.button("Move up",()->{int i=order.indexOf(name);if(i>0){Collections.swap(order,i,i-1);store.putStrings("homeRows",order);customize();}}));
            line.addView(a.button("Move down",()->{int i=order.indexOf(name);if(i<order.size()-1){Collections.swap(order,i,i+1);store.putStrings("homeRows",order);customize();}}));
        }
        a.body.addView(a.sectionTitle("Sidebar catalogues"));List<String> pins=store.strings("pinnedCatalogs",Collections.emptyList());
        List<CatalogRepository.Catalog> cats=CatalogRepository.addons(store);cats.sort(Comparator.comparingInt(c->pins.contains(c.key)?pins.indexOf(c.key):Integer.MAX_VALUE));
        if(cats.isEmpty())a.body.addView(a.text("Add a catalogue in Sources to pin it here.",14,MainActivity.MUTED));
        for(CatalogRepository.Catalog cat:cats){LinearLayout line=controls(a.body);line.addView(controlLabel(cat.name));
            line.addView(a.button(pins.contains(cat.key)?"Unpin":"Pin",()->{if(!pins.remove(cat.key))pins.add(cat.key);store.putStrings("pinnedCatalogs",pins);customize();}));
            if(pins.contains(cat.key))line.addView(a.button("Move up",()->{int i=pins.indexOf(cat.key);if(i>0){Collections.swap(pins,i,i-1);store.putStrings("pinnedCatalogs",pins);customize();}}));
        }
    }
    void settings(){
        shell("settings");title("Settings","Your space. Your preferences.");
        LinearLayout columns=a.row();columns.setGravity(Gravity.TOP);columns.setPadding(0,a.dp(18),0,0);a.body.addView(columns);
        LinearLayout left=a.column(),right=a.column();LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);lp.setMargins(0,0,a.dp(28),0);columns.addView(left,lp);columns.addView(right,new LinearLayout.LayoutParams(0,-2,1));
        settingHeading(left,"EXPERIENCE");
        setting(left,"Customize Home and sidebar",this::customize);
        setting(left,"Autoplay next episode: "+(a.prefs.getBoolean("autoplayNext",true)?"on":"off"),()->{a.prefs.edit().putBoolean("autoplayNext",!a.prefs.getBoolean("autoplayNext",true)).apply();settings();});
        String previews=a.prefs.getString("trailers","sound");
        setting(left,"Trailer previews: "+(previews.equals("sound")?"with sound":previews),()->{a.prefs.edit().putString("trailers",previews.equals("sound")?"muted":previews.equals("muted")?"off":"sound").apply();settings();});
        setting(left,"Hosted players: "+(a.prefs.getBoolean("webSources",true)?"on":"off"),()->{a.prefs.edit().putBoolean("webSources",!a.prefs.getBoolean("webSources",true)).apply();settings();});
        TextView hint=a.text("Select a title to play. Hold Select or press Menu for more actions.",12,MainActivity.MUTED);hint.setPadding(0,a.dp(16),a.dp(12),0);left.addView(hint);
        settingHeading(right,"CONNECTIONS");setting(right,"Manage sources",this::sourceSettings);
        settingHeading(right,"ON THIS DEVICE");
        setting(right,"Clear viewing progress",()->confirm("Clear viewing progress?","This resets resume positions and watched status. Saved titles and collections remain.",()->{store.clearProgress();settings();}));
        setting(right,"Clear search history",()->confirm("Clear search history?","Remove recent searches from this device.",()->{a.prefs.edit().remove("searchHistory").apply();a.toast("Search history cleared");}));
        TextView about=a.text("KMay "+BuildConfig.VERSION_NAME+"  /  Made for Katie May",11,MainActivity.MUTED);about.setPadding(0,a.dp(36),0,0);a.body.addView(about);
    }
    void settingHeading(LinearLayout parent,String title){TextView label=a.text(title,10,MainActivity.MUTED);a.style.label(label);label.setPadding(0,a.dp(14),0,a.dp(13));parent.addView(label);}
    void setting(LinearLayout parent,String label,Runnable action){Button button=a.button(label,action);button.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);button.setMaxLines(2);LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,a.dp(54));lp.setMargins(0,0,0,a.dp(8));parent.addView(button,lp);}
    void sourceSettings(){
        shell("sourceSettings");title("Sources","Connect your catalogues and playback services.");
        ProxySettings.add(a);
        a.body.addView(a.button("Manage live TV sources",a.liveScreen::sources));
        LinearLayout sources=controls(a.body);sources.addView(a.button("Add a source",a::addAddon));sources.addView(a.button("Play a direct URL",a::directUrl));
        for(JSONObject addon:Net.objects(store.array("addons"))){JSONObject manifest=addon.optJSONObject("manifest");if(manifest==null)continue;
            LinearLayout line=controls(a.body);line.addView(controlLabel(manifest.optString("name")));line.addView(a.button("Remove",()->confirm("Remove source?",manifest.optString("name"),()->{
                JSONArray out=new JSONArray();for(JSONObject old:Net.objects(store.array("addons")))if(!old.optString("base").equals(addon.optString("base")))out.put(old);store.put("addons",out);sourceSettings();
            })));
        }
    }
}
