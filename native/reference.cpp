// Process-only render reference. No endpoint/microphone capture and no recording.
#define NOMINMAX
#include <windows.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <audioclientactivationparams.h>
#include <audiopolicy.h>
#include <cstdio>
#include <algorithm>
#include <vector>
#include <cmath>

template<class T> struct P {
    T* p=nullptr;
    ~P(){if(p)p->Release();}
    T* operator->()const{return p;}
    explicit operator bool()const{return p!=nullptr;}
    void** out(){return reinterpret_cast<void**>(&p);}
};
class Init final: public IActivateAudioInterfaceCompletionHandler {
    LONG refs=1;
    P<IUnknown> marshal;
    ~Init(){CloseHandle(done);}
public:
    HANDLE done=CreateEventW(nullptr,TRUE,FALSE,nullptr);
    P<IAudioClient> client;
    Init(){CoCreateFreeThreadedMarshaler(this,&marshal.p);}
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id,void** pp) override{
        if(!pp)return E_POINTER;
        *pp=nullptr;
        if(id==__uuidof(IUnknown)||id==__uuidof(IActivateAudioInterfaceCompletionHandler)||id==__uuidof(IAgileObject)){
            *pp=static_cast<IActivateAudioInterfaceCompletionHandler*>(this);AddRef();return S_OK;
        }
        if(id==__uuidof(IMarshal)&&marshal)return marshal->QueryInterface(id,pp);
        return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef() override {return InterlockedIncrement(&refs);}
    ULONG STDMETHODCALLTYPE Release() override {LONG n=InterlockedDecrement(&refs);if(!n)delete this;return n;}
    HRESULT STDMETHODCALLTYPE ActivateCompleted(IActivateAudioInterfaceAsyncOperation* op) override{
        P<IUnknown> result;HRESULT hr=E_FAIL;
        if(SUCCEEDED(op->GetActivateResult(&hr,&result.p))&&SUCCEEDED(hr)&&result)
            result->QueryInterface(__uuidof(IAudioClient),client.out());
        SetEvent(done);return S_OK;
    }
};
struct Lowered{ISimpleAudioVolume* control;float before,now;};
struct Focus{
    std::vector<Lowered> held;
    ULONGLONG until=0;
    void restore(){
        for(auto& x:held){
            float value=0;
            if(SUCCEEDED(x.control->GetMasterVolume(&value)) && std::abs(value-x.now)<0.0001f)
                x.control->SetMasterVolume(x.before,nullptr);
            x.control->Release();
        }
        held.clear();until=0;
    }
    ~Focus(){restore();}
    void speech(DWORD pid){
        if(until)return;
        until=GetTickCount64()+12500;
        P<IMMDeviceEnumerator> en;
        if(FAILED(CoCreateInstance(__uuidof(MMDeviceEnumerator),nullptr,CLSCTX_INPROC_SERVER,__uuidof(IMMDeviceEnumerator),en.out())))return;
        P<IMMDeviceCollection> devices;UINT count=0;
        if(FAILED(en->EnumAudioEndpoints(eRender,DEVICE_STATE_ACTIVE,&devices.p))||FAILED(devices->GetCount(&count)))return;
        for(UINT n=0;n<count;++n){
            P<IMMDevice> dev;P<IAudioSessionManager2> mgr;P<IAudioSessionEnumerator> items;int cnt=0;
            if(FAILED(devices->Item(n,&dev.p))||FAILED(dev->Activate(__uuidof(IAudioSessionManager2),CLSCTX_ALL,nullptr,mgr.out()))||
               FAILED(mgr->GetSessionEnumerator(&items.p))||FAILED(items->GetCount(&cnt)))continue;
            for(int j=0;j<cnt;j++){
                P<IAudioSessionControl> ctl;P<IAudioSessionControl2> ext;DWORD who=0;AudioSessionState st;
                if(FAILED(items->GetSession(j,&ctl.p))||FAILED(ctl->QueryInterface(__uuidof(IAudioSessionControl2),ext.out()))||
                   ext->GetProcessId(&who)!=S_OK || who!=pid || FAILED(ctl->GetState(&st))||st!=AudioSessionStateActive)continue;
                P<ISimpleAudioVolume> vol;float old=0;BOOL muted=FALSE;
                if(FAILED(ctl->QueryInterface(__uuidof(ISimpleAudioVolume),vol.out()))||
                   FAILED(vol->GetMute(&muted))||muted||FAILED(vol->GetMasterVolume(&old))||old<=0.002f)continue;
                float down=old*0.065f;
                if(SUCCEEDED(vol->SetMasterVolume(down,nullptr))){
                    held.push_back({vol.p,old,down});vol.p=nullptr;
                }
            }
        }
        fprintf(stderr,"ducked TESV sessions=%u\n",unsigned(held.size()));fflush(stderr);
    }
};
static int capture(DWORD pid,HANDLE proc){
    AUDIOCLIENT_ACTIVATION_PARAMS ap{};
    ap.ActivationType=AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK;
    ap.ProcessLoopbackParams.TargetProcessId=pid;
    ap.ProcessLoopbackParams.ProcessLoopbackMode=PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE;
    PROPVARIANT arg{};arg.vt=VT_BLOB;arg.blob.cbSize=sizeof(ap);arg.blob.pBlobData=reinterpret_cast<BYTE*>(&ap);
    P<Init> cb;cb.p=new Init();P<IActivateAudioInterfaceAsyncOperation> op;
    HRESULT hr=ActivateAudioInterfaceAsync(VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK,__uuidof(IAudioClient),&arg,cb.p,&op.p);
    if(FAILED(hr)||WaitForSingleObject(cb->done,3000)!=WAIT_OBJECT_0||!cb->client)return 5;
    auto* a=cb->client.p;
    WAVEFORMATEX fmt{WAVE_FORMAT_PCM,1,16000,32000,2,16,0};
    hr=a->Initialize(AUDCLNT_SHAREMODE_SHARED,AUDCLNT_STREAMFLAGS_LOOPBACK|AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM|AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY,2000000,0,&fmt,nullptr);
    if(FAILED(hr)){fprintf(stderr,"init %08lx\n",hr);return 6;}
    P<IAudioCaptureClient> cap;
    if(FAILED(a->GetService(__uuidof(IAudioCaptureClient),cap.out()))||FAILED(a->Start()))return 7;
    HANDLE in=GetStdHandle(STD_INPUT_HANDLE),out=GetStdHandle(STD_OUTPUT_HANDLE);
    Focus focus;std::vector<BYTE> data;DWORD n=0;
    if(!WriteFile(out,"REF1",4,&n,nullptr))return 8;
    for(;;){
        if(WaitForSingleObject(proc,4)!=WAIT_TIMEOUT)break;
        DWORD avail=0;
        if(!PeekNamedPipe(in,nullptr,0,nullptr,&avail,nullptr))break;
        if(focus.until && GetTickCount64()>focus.until)focus.restore();
        while(avail--){
            char key=0;
            if(!ReadFile(in,&key,1,&n,nullptr)||!n||key=='Q')return 0;
            if(key=='R')focus.restore();
            if(key=='D')focus.speech(pid);
        }
        for(;;){
            UINT32 f=0;DWORD flags=0;BYTE* raw=nullptr;
            hr=cap->GetBuffer(&raw,&f,&flags,nullptr,nullptr);
            if(hr==AUDCLNT_S_BUFFER_EMPTY)break;
            if(FAILED(hr)||f>32000)return 9;
            data.resize(2*f);
            if(flags&AUDCLNT_BUFFERFLAGS_SILENT)std::fill(data.begin(),data.end(),0);
            else if(f)memcpy(data.data(),raw,2*f);
            cap->ReleaseBuffer(f);
            if(f && (!WriteFile(out,data.data(),2*f,&n,nullptr)||n!=2*f))return 0;
        }
    }
    a->Stop();return 0;
}
int wmain(int argc,wchar_t** argv){
    if(argc!=2)return 2;
    DWORD pid=wcstoul(argv[1],nullptr,10);
    HANDLE proc=OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION|SYNCHRONIZE,FALSE,pid);
    if(!proc)return 3;
    wchar_t path[32768]{};DWORD len=32768;
    if(!QueryFullProcessImageNameW(proc,0,path,&len))return 4;
#ifndef REFERENCE_SELF_TEST
    if(len<9||_wcsicmp(path+len-9,L"\\TESV.exe"))return 4;
#else
    auto leaf=wcsrchr(path,L'\\');if(!leaf || _wcsnicmp(leaf+1,L"python",6))return 4;
#endif
    if(FAILED(CoInitializeEx(nullptr,COINIT_MULTITHREADED)))return 10;
    int rc=capture(pid,proc);
    CoUninitialize();CloseHandle(proc);return rc;
}
