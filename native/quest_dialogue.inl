// An invitation can open a conversation. Only a separate, fresh Y on a
// highlighted entry in the live movie can choose a response. No quest list.
struct QuestDialogue {
    bool active=false,opened=false,mic=false,announced=false;
    std::uint32_t owner=0,base=0,request=0;
    std::uint64_t deadline=0,next=0,rearm=0,openedAt=0;
    std::string world,name,prompt,metadata;
    DialogueChoices menu;
    int suggestion=-1;
};
QuestDialogue g_questTalk;

void CancelMenuInput(){
    auto& t=g_questTalk;
    if(t.request){
        IpcCancel();
        if(t.mic)IpcSend("{\"command\":\"cancel_microphone_listen\"}");
    }
    t.request=0;t.suggestion=-1;t.mic=false;
}
void ResetQuestDialogue(){
    CancelMenuInput();
    g_questTalk={};
}

bool QuestOffer(const JsonValue& json,const ActorInfo& a,Offer& out){
    if(!a.baseId || json["base"].Str()!=FormIdHex(a.baseId) || !Player() || Sneaking(Player()) ||
       a.distance<0 || a.distance>300 || g_roomGuide || a.dead || !IsLivingActor(a.ref) ||
       !GameHasFocus() || IsMenuMode() || g_questTalk.active || IsMenuOpenKind(MenuKind::Dialogue))return false;
    out.source=json;
    out.label="\316\362\352\360\373\362\374 \360\340\347\343\356\342\356\360 Skyrim? ";
    return !json["words"].Str().empty() && json["words"].Str().size()<=512;
}
void BeginQuestDialogue(const ActorInfo& actor,const Offer& offer){
    const auto aim=AimAtSpeech();
    if(aim && aim!=actor.refId){
        HudMessage("\321\356\341\345\361\345\344\355\350\352 \350\347\354\345\355\350\353\361\377. \316\362\342\345\362 \355\345 \342\373\341\360\340\355.",3.f);
        return;
    }
    EndConversation(true);
    auto& t=g_questTalk;
    t.active=true;
    t.owner=actor.refId;t.base=actor.baseId;t.name=actor.name;
    t.world=g_worldId;t.prompt=offer.source["words"].Str();
    t.deadline=NowMs()+6000;
    Log("RU topic: open actor=%08X",t.owner);
    RunOn(t.owner,"Activate 00000014");
    HudMessage("\305\361\353\350 \354\345\355\376 \355\345 \356\362\352\360\373\353\356\361\374, \355\340\346\354\350 E. N - \356\362\354\345\355\340.",3.f);
}

std::string MenuMetadata(const QuestDialogue& t){
    std::string payload=",\"target_data\":{\"name\":"+JsonStr(t.menu.speaker);
    if(t.owner)payload+=",\"id\":"+JsonStr(FormIdHex(t.base))+",\"instance_id\":"+JsonStr(FormIdHex(t.owner));
    return payload+"},\"player_data\":"+EngineQuestJournal();
}
void BindMenuSpeaker(QuestDialogue& t){
    // Name collisions do not prevent manual dialogue, but they must never
    // attach a memory to a random nearby guard.
    std::uint32_t id=0,base=0;
    for(const auto& a:NearbyActors(1500.f,64)){
        if(a.dead || !a.ref || EarFold(a.name)!=EarFold(t.menu.speaker))continue;
        if(id && id!=a.refId)return;
        id=a.refId;base=a.baseId;
    }
    t.owner=id;t.base=base;t.name=t.menu.speaker;
}

bool QuestDialogueTick(bool& micWanted,bool intro=false){
    auto& t=g_questTalk;
    const auto now=NowMs();
    const bool menu=IsMenuOpenKind(MenuKind::Dialogue);
    if(!menu && !t.active)return false;
    if((!g_worldReady && !intro) || !Player() || !GameHasFocus() || IsMenuOpenKind(MenuKind::Console) ||
       IsMenuOpenKind(MenuKind::Barter) || IsMenuOpenKind(MenuKind::Container) ||
       IsMenuOpenKind(MenuKind::Book) || (t.active && t.world!=g_worldId)){
        ResetQuestDialogue();return false;
    }
    if(!menu){
        if(t.opened || IsMenuMode() || now>=t.deadline || Pressed('N')){
            ResetQuestDialogue();return false;
        }
        return true;
    }
    if(!t.active){
        // A quest scene may itself offer the player a choice. Only operate its
        // existing menu. No Activate, actor restraint or package change here.
        if(!intro && road.active)RoadStop(false);
        if(!intro && (g_pending!=Pending::None || g_targetRef || !g_sceneGroup.empty()))EndConversation(true);
        t.active=true;t.world=g_worldId;
    }
    if(!t.opened){t.opened=true;t.openedAt=now;t.next=now;}
    if(!t.prompt.empty() && now>t.openedAt+15000)t.prompt.clear();
    const bool yes=Pressed('Y'),no=Pressed('N');
    if(Pressed('V')){
        ShowPrivacyOnce();
        micWanted=!micWanted;
        if(!intro)g_micMode=false;
        CancelMenuInput();t.prompt.clear();
        HudMessage(micWanted?"\314\350\352\360\356\364\356\355 \342\352\353\376\367\345\355. \321\352\340\346\350 \356\362\342\345\362 \350\353\350 \345\343\356 \355\356\354\345\360.":"\314\350\352\360\356\364\356\355 \342\373\352\353\376\367\345\355.",2.5f);
    }
    if(no){
        CancelMenuInput();t.prompt.clear();t.rearm=now+400;
        HudMessage("\302\373\341\356\360 \356\362\354\345\355\345\355.",1.5f);
        return true;
    }
    if(t.request && t.mic && !micWanted)CancelMenuInput();
    if(!yes && now<t.next)return true;
    t.next=now+115;
    DialogueChoices shown;
    if(!EngineDialogueChoices(shown)){
        if(t.request || t.suggestion>=0)CancelMenuInput();
        t.menu={};t.metadata.clear();
        if(!t.announced && now>t.openedAt+7500){
            t.announced=true;
            Log("RU topic: waiting for readable dialogue choices");
        }
        return true;
    }
    if(t.owner){
        ActorInfo who;
        if(!FindActor(t.owner,who) || who.baseId!=t.base || who.dead ||
           EarFold(shown.speaker)!=EarFold(t.name) || InCombat(who.ref) || InCombat(Player())){
            ResetQuestDialogue();
            return true;
        }
    }
    if(!(shown==t.menu)){
        CancelMenuInput();
        if(!t.menu.labels.empty())t.prompt.clear();
        t.menu=std::move(shown);
        if(!intro && !t.owner)BindMenuSpeaker(t);
        if(!intro)t.metadata=MenuMetadata(t);
        t.rearm=now+350;
        if(!t.announced && micWanted){
            HudMessage("\321\352\340\346\350 \356\362\342\345\362 \350\353\350 \355\356\354\345\360. Y - \342\373\341\360\340\362\374, N - \356\362\354\345\355\350\362\374.",4.f);
        }
        t.announced=true;
        Log("RU topic: menu actor=%08X entries=%u",t.owner,unsigned(t.menu.labels.size()));
        return true;
    }
    if(t.suggestion>=0){
        if(now>=t.deadline){CancelMenuInput();return true;}
        if(!yes)return true;
        const int chosen=t.suggestion;
        t.suggestion=-1;t.rearm=now+900;
        if(!EngineSelectMenuChoice(t.menu,chosen,true)){
            HudMessage("\314\345\355\376 \350\347\354\345\355\350\353\356\361\374. \317\356\342\362\356\360\350 \356\362\342\345\362.",2.f);return true;
        }
        if(t.owner)IpcSend(BasePayload("ru_topic_receipt")+t.metadata+
                             ",\"ru_choice\":"+JsonStr(t.menu.labels[chosen])+"}");
        Log("RU topic: selected actor=%08X index=%d",t.owner,chosen);
        t.menu={};t.metadata.clear();
        return true;
    }
    if(t.request){
        if(now>=t.deadline){CancelMenuInput();t.rearm=now+1500;return true;}
        IpcFrame frame;
        while(IpcPoll(frame)){
            if(frame.requestId!=t.request)continue;
            JsonValue value;
            if(!frame.error.empty() || !ParseJson(frame.json,value)){
                CancelMenuInput();t.rearm=now+1500;return true;
            }
            if(!frame.last){
                if(value["speech_started"].Truthy())t.deadline=now+38000;
                continue;
            }
            t.request=0;
            const double n=value["ru_pick"].Num(-1);
            if(value["status"].Str()=="ok" && n>=0 && n<t.menu.labels.size() && int(n)==n &&
               EngineSelectMenuChoice(t.menu,int(n),false)){
                t.suggestion=int(n);
                t.deadline=now+20000;
                HudMessage("[Y] "+t.menu.labels[t.suggestion]+"   [N] \356\362\354\345\355\340",9.f);
            } else {
                if(!t.mic || !value["transcript"].Str().empty())
                    HudMessage("\323\362\356\367\355\350 \356\362\342\345\362 \350\353\350 \361\352\340\346\350 \355\356\354\345\360 \342\340\360\350\340\355\362\340.",2.5f);
                t.rearm=now+(value["status"].Str()=="error"?2000:250);
            }
            break;
        }
        return true;
    }
    if(now<t.rearm || (t.prompt.empty() && !micWanted))return true;
    if(t.owner && EngineSpeakerBusy(t.owner)){t.rearm=now+330;return true;}
    t.mic=t.prompt.empty();
    std::string payload=intro?"{\"command\":\"listen_for_speech\",\"world_id\":\"helgen_mic\"":
                              BasePayload(t.mic?"listen_for_speech":"ru_topic_match");
    payload+=t.metadata+",\"ru_menu\":[";
    for(size_t i=0;i<t.menu.labels.size();++i)payload+=(i?",":"")+JsonStr(t.menu.labels[i]);
    payload+="]";
    if(t.mic)payload+=",\"timeout\":10";
    else payload+=",\"prompt\":"+JsonStr(t.prompt);
    t.prompt.clear();
    t.request=IpcRequest(payload+"}");
    t.deadline=now+(t.mic?15500:4500);
    return true;
}
