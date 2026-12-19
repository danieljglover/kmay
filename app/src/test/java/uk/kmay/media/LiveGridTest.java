package uk.kmay.media;

import org.json.*;
import org.junit.Test;
import static org.junit.Assert.*;
import java.util.*;

public class LiveGridTest {
    static final long NOW=1_800_000_000L;
    JSONObject row(String id,int n,String genre,boolean listed,String... members)throws Exception{JSONObject j=new JSONObject().put("id",id).put("n",n).put("name","Channel "+n).put("genre",genre).put("listed",listed);if(members.length>0)j.put("members",new JSONArray(Arrays.asList(members)));return j;}
    JSONObject programme(long start,long end,String title)throws Exception{return new JSONObject().put("start",start).put("end",end).put("title",title);}
    List<LiveGrid.Row> rows()throws Exception{return LiveGrid.rows(new JSONArray().put(row("g:news",501,"News",true,"bbc-a","bbc-b")).put(row("film",312,"Movies",true)).put(row("quiet",1100,"Entertainment",false)).put(row("kids",201,"Kids",true)));}

    @Test public void favouritesHiddenAndRecentsMatchAnyMemberOfAGroupedRow()throws Exception{
        List<LiveGrid.Row> all=rows();Set<String> none=Collections.emptySet();
        assertEquals(Arrays.asList("g:news","film","kids"),ids(LiveGrid.filter(all,LiveGrid.ALL,none,none,List.of(),List.of(),false)));
        assertEquals(4,LiveGrid.filter(all,LiveGrid.ALL,none,none,List.of(),List.of(),true).size());
        assertEquals(List.of("g:news"),ids(LiveGrid.filter(all,LiveGrid.FAVOURITES,Set.of("bbc-b"),none,List.of(),List.of(),false)));
        // Hidden only when every member is hidden: the viewer may have hidden one duplicate on purpose.
        assertEquals(4,LiveGrid.filter(all,LiveGrid.ALL,none,Set.of("bbc-a"),List.of(),List.of(),true).size());
        assertFalse(ids(LiveGrid.filter(all,LiveGrid.ALL,none,Set.of("bbc-a","bbc-b"),List.of(),List.of(),true)).contains("g:news"));
        assertEquals(List.of("g:news"),ids(LiveGrid.filter(all,LiveGrid.HIDDEN,none,Set.of("bbc-a","bbc-b"),List.of(),List.of(),true)));
        assertEquals(Arrays.asList("kids","g:news"),ids(LiveGrid.filter(all,LiveGrid.RECENT,none,none,List.of("kids","bbc-a"),List.of(),false)));
        assertEquals(List.of("film"),ids(LiveGrid.filter(all,"Movies",none,none,List.of(),List.of(),false)));
        assertEquals(Arrays.asList("film","g:news"),ids(LiveGrid.filter(all,LiveGrid.FAVOURITES,Set.of("film","g:news"),none,List.of(),List.of("film"),false)));
        Map<String,Integer> counts=LiveGrid.genreCounts(all,none,false);assertEquals(3,(int)counts.get(LiveGrid.ALL));assertNull(counts.get("Entertainment"));
    }
    @Test public void gapsMergeAndSplitIntoTwoHourPiecesSoRightNeverJumpsADay()throws Exception{
        long from=LiveGrid.floor(NOW);
        List<JSONObject> list=Arrays.asList(programme(from-600,from+1800,"On now"),programme(from+1800,from+1800+300,"Short"),programme(from+5*3600,from+6*3600,"Later"));
        List<LiveGrid.Cell> cells=LiveGrid.cells(list,from,from+8*3600,true);
        assertEquals("On now",cells.get(0).title());assertEquals(from-600,cells.get(0).start);
        assertEquals("Short",cells.get(1).title());
        List<LiveGrid.Cell> gaps=new ArrayList<>();for(LiveGrid.Cell c:cells)if(c.programme==null)gaps.add(c);
        // The 5 h 25 min gap after "Short" becomes 2 h + 2 h + 1 h 25 min, starting where the gap starts.
        assertEquals(Arrays.asList(LiveGrid.SPAN,LiveGrid.SPAN,5*3600-2100-2*LiveGrid.SPAN),Arrays.asList(gaps.get(0).end-gaps.get(0).start,gaps.get(1).end-gaps.get(1).start,gaps.get(2).end-gaps.get(2).start));
        assertEquals(from+2100,gaps.get(0).start);
        assertEquals("Later",cells.stream().filter(c->c.programme!=null).reduce((x,y)->y).get().title());
        assertTrue(LiveGrid.cells(Collections.emptyList(),from,from+3600,false).get(0).loading);
        assertEquals(1,LiveGrid.at(cells,from+1900));assertEquals(0,LiveGrid.at(cells,from));
    }
    @Test public void cursorTimeAndWindowNeverGoIntoThePast(){
        long now=NOW,floor=LiveGrid.floor(now);
        assertEquals(now,LiveGrid.focusTime(new LiveGrid.Cell(now-600,now+600,null,false),now));
        assertEquals(now+900,LiveGrid.focusTime(new LiveGrid.Cell(now+900,now+1800,null,false),now));
        assertEquals(floor,LiveGrid.window(floor-3600,now,now));
        assertEquals(floor,LiveGrid.window(floor,now+3000,now));
        assertEquals(LiveGrid.floor(now+6000)-LiveGrid.SLOT,LiveGrid.window(floor,now+6000,now));
        assertEquals(LiveGrid.floor(now+LiveGrid.WEEK-LiveGrid.SPAN),LiveGrid.window(floor,now+LiveGrid.WEEK*2,now));
    }
    @Test public void typedNumbersJumpToTheChannelOrTheNextHigherOne()throws Exception{
        List<LiveGrid.Row> all=rows();all.sort(Comparator.comparingInt(r->r.number));
        assertEquals(1,LiveGrid.number(all,312));
        assertEquals(1,LiveGrid.number(all,302));
        assertEquals(-1,LiveGrid.number(all,9999));
        assertEquals("g:news",LiveGrid.find(all,"bbc-b").id);
    }
    @Test public void cacheMergesBlockBoundaryCopiesAndExpires()throws Exception{
        LiveGrid.Cache cache=new LiveGrid.Cache();long block=LiveGrid.Cache.block(NOW),edge=block+LiveGrid.Cache.BLOCK;
        assertEquals(List.of(block),cache.missing("r",NOW,NOW+60,NOW));
        cache.put("r",block,new JSONArray().put(programme(edge-600,edge+600,"Spans")),NOW);
        cache.put("r",edge,new JSONArray().put(programme(edge-600,edge+600,"Spans")).put(programme(edge+600,edge+1200,"Next")),NOW);
        assertEquals(2,cache.range("r",block,edge+LiveGrid.Cache.BLOCK).size());
        assertEquals("Spans",cache.at("r",edge+10).optString("title"));
        assertEquals("Next",cache.after("r",edge-600).optString("title"));
        assertTrue(cache.missing("r",NOW,NOW+60,NOW).isEmpty());
        assertEquals(List.of(block),cache.missing("r",NOW,NOW+60,NOW+LiveGrid.Cache.TTL+1));
    }
    static List<String> ids(List<LiveGrid.Row> rows){List<String> out=new ArrayList<>();for(LiveGrid.Row r:rows)out.add(r.id);return out;}
}
