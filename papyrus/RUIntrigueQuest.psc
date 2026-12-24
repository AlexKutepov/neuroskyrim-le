Scriptname RUIntrigueQuest extends Quest

Bool busy = False
Float[] ends
Float nextMoon = 0.0
Float nextMead = 0.0

Event OnInit()
    ends = new Float[3]
    RegisterForModEvent("RUOfficeOrder", "OnOffice")
EndEvent

ReferenceAlias Function Slot(Int i)
    Return GetAlias(i) as ReferenceAlias
EndFunction

Actor Function Held(Int i)
    Return Slot(i).GetReference() as Actor
EndFunction

Bool Function Put(Int i, Actor a)
    Slot(i).ForceRefTo(a)
    Return Held(i) == a
EndFunction

Form Function Item(Int id)
    Return Game.GetFormFromFile(id, "RUIntrigue.esp")
EndFunction

Bool Function Eligible(Actor a, Actor p)
    Return a && p && a != p && !a.IsDead() && !a.IsChild() && !a.IsDisabled() && !p.IsDead() && !a.IsInCombat() && !p.IsInCombat() && !a.GetCurrentScene() && !p.GetCurrentScene() && a.GetDistance(p) <= 460.0
EndFunction

Int Function FindGuard(Actor who)
    Int i = 4
    While i <= 6
        If Held(i) == who
            Return i
        EndIf
        i += 1
    EndWhile
    Return -1
EndFunction

Function UpdateCovers(Bool closeAll)
    Float now = Utility.GetCurrentGameTime()
    Int i = 4
    Float nextEnd = 0.0
    While i <= 6
        Actor g = Held(i)
        If g
            If closeAll || g.IsDead() || now >= ends[i - 4] || !g.IsBribed()
                If g.IsBribed()
                    g.SetBribed(False)
                EndIf
                Slot(i).Clear()
                ends[i - 4] = 0.0
            ElseIf nextEnd == 0.0 || ends[i - 4] < nextEnd
                nextEnd = ends[i - 4]
            EndIf
        EndIf
        i += 1
    EndWhile
    UnregisterForUpdateGameTime()
    If nextEnd > now
        RegisterForSingleUpdateGameTime((nextEnd - now) * 24.0 + 0.01)
    EndIf
EndFunction

Event OnUpdateGameTime()
    If busy
        RegisterForSingleUpdateGameTime(0.05)
    Else
        busy = True
        UpdateCovers(False)
        busy = False
    EndIf
EndEvent

; Mutate only these fixed forms. Validate exact inventory deltas and compensate
; a failed addition before returning a failed receipt. No model-supplied amounts.
Bool Function Convert(Actor p, Form input, Int cost, Form output, Int quantity)
    If !input || !output || input == output || quantity <= 0 || cost < 0
        Return False
    EndIf
    Int before = p.GetItemCount(input)
    Int heldBefore = p.GetItemCount(output)
    If before < cost
        Return False
    EndIf
    If cost > 0
        p.RemoveItem(input, cost, True)
        If p.GetItemCount(input) != before - cost
            Return False
        EndIf
    EndIf
    p.AddItem(output, quantity, True)
    If p.GetItemCount(output) == heldBefore + quantity
        Return True
    EndIf
    If cost > 0 && p.GetItemCount(input) == before - cost && p.GetItemCount(output) == heldBefore
        p.AddItem(input, cost, True)
    EndIf
    Return False
EndFunction

Bool Function Arrange(Actor who, Actor p, Bool byLetter, Int price)
    Int i = FindGuard(None)
    Faction hold = who.GetCrimeFaction()
    If i < 4 || !hold || hold.GetCrimeGold() != 0 || who.IsBribed() || who.IsArrestingTarget() || FindGuard(who) >= 4
        Return False
    EndIf
    Form token = Game.GetForm(15)
    Int n = price
    Float days = 1.0
    If byLetter
        token = Item(0x802)
        n = 1
        days = 0.25
    EndIf
    If !token || p.GetItemCount(token) < n || !Put(i, who)
        Return False
    EndIf
    Int prior = p.GetItemCount(token)
    Int pocket = who.GetItemCount(token)
    who.SetBribed(True)
    If !who.IsBribed() || !Eligible(who, p)
        who.SetBribed(False)
        Slot(i).Clear()
        Return False
    EndIf
    p.RemoveItem(token, n, True, who)
    Int checks = 0
    While checks < 10 && (p.GetItemCount(token) != prior - n || who.GetItemCount(token) != pocket + n)
        Utility.Wait(0.05)
        checks += 1
    EndWhile
    If p.GetItemCount(token) != prior - n || who.GetItemCount(token) != pocket + n
        who.SetBribed(False)
        Slot(i).Clear()
        Return False
    EndIf
    ends[i - 4] = Utility.GetCurrentGameTime() + days
    UpdateCovers(False)
    Return True
EndFunction

; A witnessed offence in this plugin cannot erase or reduce any vanilla bounty.
; At most one new report per order, even when several patrols have sight.
Function Witness(Actor p)
    Int i = 7
    While i <= 10
        Actor g = Held(i)
        If g && !g.IsDead() && !g.IsDisabled() && !g.GetCurrentScene() && !g.IsInCombat() && g.GetDistance(p) <= 850.0 && FindGuard(g) < 4
            Faction hold = g.GetCrimeFaction()
            If hold && g.HasLOS(p) && p.IsDetectedBy(g)
                Int old = hold.GetCrimeGold()
                hold.ModCrimeGold(40, False)
                If hold.GetCrimeGold() >= old + 40
                    Put(12, g)
                EndIf
                Return
            EndIf
        EndIf
        i += 1
    EndWhile
EndFunction

Bool Function ApplyOrder(String code, Actor who, Actor p, Float agreed)
    Form gold = Game.GetForm(15)
    If code == "paidcover"
        If agreed < 1.0 || agreed > 9999.0 || (agreed as Int) != agreed
            Return False
        EndIf
        Return Arrange(who, p, False, agreed as Int)
    ElseIf agreed != 0.0
        Return False
    ElseIf code == "writ"
        Return Arrange(who, p, True, 0)
    EndIf
    If code == "guild" || code == "syndicate"
        If Held(2) || Held(11)
            Return False
        EndIf
        Int stamp = 2
        Form doc = Item(0x801)
        If code == "syndicate"
            stamp = 11
            doc = Item(0x806)
        EndIf
        If Put(stamp, p)
            If Convert(p, gold, 0, doc, 1)
                Return True
            EndIf
            Slot(stamp).Clear()
        EndIf
        Return False
    EndIf
    If Held(2) != p && Held(11) != p
        Return False
    EndIf
    If code == "inspect"
        Return Put(3, who)
    ElseIf code == "audit" && Held(3) == who
        Int witnesses = 0
        Int i = 4
        While i <= 6
            If Held(i)
                witnesses += 1
            EndIf
            i += 1
        EndWhile
        If witnesses > 0 && Convert(p, gold, 0, Item(0x803), witnesses)
            UpdateCovers(True)
            Return True
        EndIf
    ElseIf code == "papers"
        Return Convert(p, gold, 50, Item(0x802), 1)
    ElseIf code == "mead"
        Return Convert(p, gold, 45, Item(0x804), 3)
    ElseIf code == "moon"
        Return Convert(p, gold, 90, Item(0x805), 3)
    ElseIf code == "sellmoon" && Utility.GetCurrentGameTime() >= nextMoon
        If Convert(p, Item(0x805), 3, gold, 135)
            nextMoon = Utility.GetCurrentGameTime() + 1.0
            Return True
        EndIf
    ElseIf code == "sellmead" && Utility.GetCurrentGameTime() >= nextMead
        If Convert(p, Item(0x804), 3, gold, 60)
            nextMead = Utility.GetCurrentGameTime() + 1.0
            Return True
        EndIf
    EndIf
    Return False
EndFunction

Function OnOffice(String ev, String arg, Float number, Form sender)
    Actor who = sender as Actor
    Actor p = Game.GetPlayer()
    If ev != "RUOfficeOrder" || busy || !who || Held(0) != who || Held(1)
        Return
    EndIf
    busy = True
    UpdateCovers(False)
    If Held(0) == who && Eligible(who, p) && ApplyOrder(arg, who, p, number)
        If arg == "papers" || arg == "moon" || arg == "sellmoon"
            Witness(p)
        EndIf
        Put(1, who)
    EndIf
    Int i = 7
    While i <= 10
        Slot(i).Clear()
        i += 1
    EndWhile
    busy = False
    Slot(0).Clear()
EndFunction
