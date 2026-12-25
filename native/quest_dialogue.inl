// Included in controller.cpp. Consent is transient, bound to this particular
// reference and world; topic text comes from the player's own ESM index.
struct QuestDialogue {
    Offer offer;
    std::string world,name;
    std::uint32_t base=0,quest=0;
    int before=-1;
    std::uint64_t deadline=0,next=0;
    bool opened=false,asked=false,selected=false;
};
QuestDialogue g_questTalk;

const JsonValue& QuestPath(const std::string& route) {
    static const JsonValue paths=[](){
        std::ifstream in(GameRoot()+"ru_local_topics.json");
        std::stringstream buf;
        buf<<in.rdbuf();
        JsonValue data;
        if(!ParseJson(buf.str(),data))return JsonValue{};
        return data;
    }();
    return paths[route];
}

bool QuestOffer(const JsonValue& json,const ActorInfo& a,Offer& out) {
    const auto quest=NativeQuestId(a.baseId);
    const auto& path=QuestPath(json["route"].Str());
    const auto& steps=path["steps"].items;
    const auto stage=EngineNativeQuestStage(quest);
    if(!quest || stage<0 || (a.baseId==0x13BA9 ? stage!=10 : stage>=10) ||
       json["stage"].Num(-1)!=stage || path["actor"].Str()!=FormIdHex(a.baseId) ||
       json["base"].Str()!=FormIdHex(a.baseId) || path["quest"].Str()!=FormIdHex(quest) ||
       json["quest"].Str()!=FormIdHex(quest) || steps.size()!=(a.baseId==0x13BA9 ? 1u : 2u) ||
       !Player() || Sneaking(Player()) || a.distance<0 || a.distance>300 || g_roomGuide ||
       a.dead || !IsLivingActor(a.ref) || !GameHasFocus() || IsMenuMode() ||
       IsMenuOpenKind(MenuKind::Dialogue) || g_questTalk.offer.ref)return false;
    for(const auto& step:steps)if(step.Str().empty() || step.Str().size()>300)return false;
    out.source=json;
    out.label=json["label"].Str();
    return !out.label.empty() && out.label.size()<380;
}

void BeginQuestDialogue(const ActorInfo& actor,const Offer& offer) {
    auto aim=AimAtSpeech();
    if(aim && aim!=actor.refId){
        HudMessage("\321\356\341\345\361\345\344\355\350\352 \350\347\354\345\355\350\353\361\377. \316\362\342\345\362 \355\345 \342\373\341\360\340\355.",3.f);
        return;
    }
    EndConversation(true);
    auto& t=g_questTalk;
    t.offer=offer;
    t.world=g_worldId;
    t.base=actor.baseId;
    t.name=actor.name;
    t.quest=NativeQuestId(t.base);
    t.before=int(offer.source["stage"].Num(-1));
    t.deadline=NowMs()+6000;
    Log("RU topic: consent actor=%08X quest=%08X before=%d",offer.ref,t.quest,t.before);
    RunOn(offer.ref,"Activate 00000014");
    HudMessage("\305\361\353\350 \354\345\355\376 \355\345 \356\362\352\360\373\353\356\361\374, \355\340\346\354\350 E. N - \356\362\354\345\355\340.",4.f);
}

void ReportQuestDialogue(int stage) {
    const auto& t=g_questTalk;
    Log("RU topic: receipt quest=%08X stage=%d selected=%d",t.quest,stage,int(t.selected));
    IpcSend(BasePayload("ru_topic_receipt")+",\"route\":"+JsonStr(t.offer.source["route"].Str())+
            ",\"quest\":"+JsonStr(FormIdHex(t.quest))+",\"selected\":"+(t.selected?"true":"false")+
            ",\"target_data\":{\"id\":"+JsonStr(FormIdHex(t.base))+",\"instance_id\":"+JsonStr(FormIdHex(t.offer.ref))+
            ",\"name\":"+JsonStr(t.name)+",\"ru_task_stage\":"+std::to_string(stage)+"}}");
}

bool QuestDialogueTick(bool focus) {
    auto& t=g_questTalk;
    if(!t.offer.ref)return false;
    auto stop=[&](){t=QuestDialogue{};return false;};
    if(!focus || !g_worldReady || t.world!=g_worldId || Pressed('N'))return stop();
    const auto now=NowMs();
    const bool menu=IsMenuOpenKind(MenuKind::Dialogue);
    if(!menu && (t.opened || IsMenuMode())){
        if(t.opened && t.selected){
            const auto stage=EngineNativeQuestStage(t.quest);
            if(stage>=10 && stage!=t.before)ReportQuestDialogue(stage);
        }
        return stop();
    }
    if(now<t.next)return true;
    t.next=now+160;
    const auto stage=EngineNativeQuestStage(t.quest);
    if(stage!=t.before){
        if(stage>=10)ReportQuestDialogue(stage);
        return stop();
    }
    if(now>=t.deadline){
        Log("RU topic: timeout menu=%d opening=%d selected=%d",int(menu),int(t.asked),int(t.selected));
        if(!t.selected)HudMessage("\317\360\356\344\356\353\346\350 \360\340\347\343\356\342\356\360 \342\360\363\367\355\363\376 \367\345\360\345\347 \354\345\355\376 Skyrim.",3.5f);
        return stop();
    }
    if(!menu || t.selected)return true;
    ActorInfo actor;
    if(!EngineActorById(t.offer.ref,actor) || actor.dead || actor.baseId!=t.base || actor.distance>330 ||
       !Player() || InCombat(Player()) || InCombat(actor.ref) || EngineInVanillaScene(0x14) ||
       EngineInVanillaScene(actor.refId))return stop();
    if(!t.opened){
        t.opened=true;
        t.deadline=now+15000;
    }
    const auto& steps=QuestPath(t.offer.source["route"].Str())["steps"].items;
    int action=EngineChooseQuestTopic(t.name,t.asked?"":steps.front().Str(),steps.size()==2?steps.back().Str():"");
    if(action==0)return true;
    Log("RU topic: menu action=%d quest=%08X",action,t.quest);
    if(action<0){
        HudMessage("\302\373\341\345\360\350 \356\362\342\345\362 \342 \354\345\355\376 Skyrim.",3.f);
        return stop();
    }
    if(action==1 && steps.size()==2){
        t.asked=true;
        t.next=now+750;
        t.deadline=now+45000;
        return true;
    }
    t.selected=true;
    ReportQuestDialogue(stage);
    // Braith's persuasion method is always the player's decision.
    if(steps.size()==1)return stop();
    t.deadline=now+15000;
    return true;
}
