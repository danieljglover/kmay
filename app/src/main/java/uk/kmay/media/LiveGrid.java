package uk.kmay.media;

import org.json.*;
import java.util.*;

/** TV guide model: rows, filters, programme cells, remote cursor rules and the programme cache.
 *  No Android types, so the guide's behaviour is covered by JVM tests. Times are UTC seconds. */
final class LiveGrid {
    static final long SLOT=1800,SPAN=7200,DAY=86400,WEEK=7*DAY;
    static final String ALL="All channels",FAVOURITES="Favourites",RECENT="Recently watched",HIDDEN="Hidden channels";

    /** One guide row: a channel, or equivalent channels from several sources (members). */
    static final class Row {
        final JSONObject json;final String id,name,genre,logo,country;final int number;final List<String> members=new ArrayList<>();final boolean listed;
        Row(JSONObject j){json=j;id=j.optString("id");name=j.optString("name");genre=j.optString("genre");logo=j.optString("logo");country=j.optString("country");number=j.optInt("n");listed=j.optBoolean("listed",true);
            JSONArray m=j.optJSONArray("members");if(m!=null)for(int i=0;i<m.length();i++)members.add(m.optString(i));if(members.isEmpty())members.add(id);}
        boolean in(Collection<String> ids){if(ids.contains(id))return true;for(String m:members)if(ids.contains(m))return true;return false;}
        boolean is(String value){return id.equals(value)||members.contains(value);}
        String label(){return (number>0?number+"  ":"")+name;}
    }
    /** A programme, or a gap with no published listing (programme == null). */
    static final class Cell {
        final long start,end;final JSONObject programme;final boolean loading;
        Cell(long start,long end,JSONObject programme,boolean loading){this.start=start;this.end=end;this.programme=programme;this.loading=loading;}
        boolean airing(long now){return start<=now&&now<end;}
        String title(){return programme!=null?programme.optString("title","Untitled programme"):loading?"Loading…":"No programme information";}
    }

    static List<Row> rows(JSONArray values){List<Row> out=new ArrayList<>();if(values!=null)for(int i=0;i<values.length();i++){JSONObject j=values.optJSONObject(i);if(j!=null)out.add(new Row(j));}return out;}
    static Row find(List<Row> rows,String id){for(Row r:rows)if(r.is(id))return r;return null;}

    /** Rows for a chip. Hidden rows (every member hidden) appear only under Hidden channels; channels without
     *  listings only with allListings or in personal views. Favourites keep the viewer's own order. */
    static List<Row> filter(List<Row> all,String view,Set<String> favourites,Set<String> hidden,List<String> recent,List<String> order,boolean allListings){
        List<Row> out=new ArrayList<>();boolean personal=view.equals(FAVOURITES)||view.equals(RECENT)||view.equals(HIDDEN);
        for(Row r:all){
            boolean isHidden=!hidden.isEmpty()&&hidden.containsAll(r.members)||hidden.contains(r.id);
            if(view.equals(HIDDEN)!=isHidden)continue;
            if(!personal&&!allListings&&!r.listed)continue;
            if(view.equals(FAVOURITES)&&!r.in(favourites))continue;
            if(view.equals(RECENT)&&!r.in(recent))continue;
            if(!personal&&!view.equals(ALL)&&!r.genre.equals(view))continue;
            out.add(r);
        }
        if(view.equals(RECENT))out.sort(Comparator.comparingInt(r->rank(recent,r)));
        if(view.equals(FAVOURITES)&&!order.isEmpty())out.sort(Comparator.comparingInt(r->rank(order,r)));
        return out;
    }
    static int rank(List<String> order,Row r){int best=Integer.MAX_VALUE;for(int i=0;i<order.size();i++)if(r.is(order.get(i))){best=i;break;}return best;}
    static Map<String,Integer> genreCounts(List<Row> all,Set<String> hidden,boolean allListings){
        Map<String,Integer> counts=new LinkedHashMap<>();
        for(Row r:all){if(hidden.containsAll(r.members)&&!hidden.isEmpty()||!allListings&&!r.listed)continue;counts.merge(ALL,1,Integer::sum);counts.merge(r.genre,1,Integer::sum);}
        return counts;
    }
    /** Typed channel number: that channel, else the next higher one (as on Sky); -1 when beyond the list. */
    static int number(List<Row> rows,int number){int best=-1;for(int i=0;i<rows.size();i++){int n=rows.get(i).number;if(n==number)return i;if(n>number&&(best<0||n<rows.get(best).number))best=i;}return best;}

    static long floor(long t){return Math.floorDiv(t,SLOT)*SLOT;}
    /** Cells covering [from,to): programmes keep their real times; long gaps are split into two-hour pieces
     *  so Right never jumps across a whole day of missing listings. */
    static List<Cell> cells(List<JSONObject> programmes,long from,long to,boolean loaded){
        List<Cell> out=new ArrayList<>();long cursor=from;
        for(JSONObject p:programmes){long s=p.optLong("start"),e=p.optLong("end");if(e<=cursor||e<=s)continue;if(s>=to)break;
            if(s>cursor)gap(out,cursor,s,loaded);out.add(new Cell(s,e,p,false));cursor=e;}
        if(cursor<to)gap(out,cursor,to,loaded);
        return out;
    }
    static void gap(List<Cell> out,long from,long to,boolean loaded){for(long s=from;s<to;){long e=Math.min(to,s+SPAN);out.add(new Cell(s,e,null,!loaded));s=e;}}
    static int at(List<Cell> cells,long time){for(int i=0;i<cells.size();i++)if(cells.get(i).start<=time&&time<cells.get(i).end)return i;return cells.isEmpty()?-1:time<cells.get(0).start?0:cells.size()-1;}
    /** The cursor's time for a newly focused cell: its start, but never before now. */
    static long focusTime(Cell cell,long now){return Math.max(cell.start,now);}
    /** Window start keeping the focused time visible: earliest the current half hour, latest a week ahead. */
    static long window(long start,long time,long now){
        long earliest=floor(now),latest=floor(now+WEEK-SPAN);
        if(time<start)start=floor(time);else if(time>=start+SPAN-SLOT)start=floor(time)-SLOT;
        return Math.max(earliest,Math.min(latest,start));
    }

    /** Programmes by row in six-hour UTC blocks, refreshed after 30 minutes. Copies of a programme that
     *  spans a block boundary are merged by start time. */
    static final class Cache {
        static final long BLOCK=21600,TTL=1800;
        final Map<String,TreeMap<Long,JSONObject>> programmes=new HashMap<>();
        final Map<String,Long> loaded=new HashMap<>();
        static long block(long t){return Math.floorDiv(t,BLOCK)*BLOCK;}
        List<Long> missing(String row,long from,long to,long now){List<Long> out=new ArrayList<>();for(long b=block(from);b<to;b+=BLOCK){Long at=loaded.get(row+":"+b);if(at==null||now-at>TTL)out.add(b);}return out;}
        boolean has(String row,long from,long to){for(long b=block(from);b<to;b+=BLOCK)if(!loaded.containsKey(row+":"+b))return false;return true;}
        void put(String row,long block,JSONArray values,long now){
            if(programmes.size()>600&&!programmes.containsKey(row)){programmes.clear();loaded.clear();}
            TreeMap<Long,JSONObject> map=programmes.computeIfAbsent(row,k->new TreeMap<>());map.subMap(block,block+BLOCK).clear();
            if(values!=null)for(int i=0;i<values.length();i++){JSONObject p=values.optJSONObject(i);if(p!=null)map.put(p.optLong("start"),p);}
            loaded.put(row+":"+block,now);
        }
        List<JSONObject> range(String row,long from,long to){
            TreeMap<Long,JSONObject> map=programmes.get(row);List<JSONObject> out=new ArrayList<>();if(map==null)return out;
            Map.Entry<Long,JSONObject> before=map.lowerEntry(from);if(before!=null&&before.getValue().optLong("end")>from)out.add(before.getValue());
            out.addAll(map.subMap(from,true,to,false).values());return out;
        }
        JSONObject at(String row,long time){for(JSONObject p:range(row,time,time+1))if(p.optLong("start")<=time&&time<p.optLong("end"))return p;return null;}
        JSONObject after(String row,long time){TreeMap<Long,JSONObject> map=programmes.get(row);if(map==null)return null;Map.Entry<Long,JSONObject> e=map.higherEntry(time);return e==null?null:e.getValue();}
    }
}
