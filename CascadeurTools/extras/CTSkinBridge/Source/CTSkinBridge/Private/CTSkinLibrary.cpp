#include "CTSkinLibrary.h"

#include "Components/PoseableMeshComponent.h"
#include "Engine/SkeletalMesh.h"
#include "SkinnedAssetCompiler.h"
#include "Modules/ModuleManager.h"
#include "Rendering/SkeletalMeshRenderData.h"
#include "Rendering/SkinWeightVertexBuffer.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Engine/World.h"
#include "GameFramework/Actor.h"
#include "Misc/Crc.h"
#include "Components/PointLightComponent.h"
#include "Materials/MaterialInterface.h"
#include "Materials/Material.h"

IMPLEMENT_MODULE(FDefaultModuleImpl, CTSkinBridge)

namespace
{
    TWeakObjectPtr<UPoseableMeshComponent> Active;
    TWeakObjectPtr<AActor> Owner;
    TWeakObjectPtr<USceneCaptureComponent2D> Camera;

    bool IsPreview(UPoseableMeshComponent* P)
    {
        return IsValid(P) && Active.Get()==P && Owner.IsValid() && Camera.IsValid()
            && P->GetOwner()==Owner.Get() && Camera->GetOwner()==Owner.Get()
            && Owner->HasAnyFlags(RF_Transient) && P->IsRegistered();
    }
}

UPoseableMeshComponent* UCTSkinLibrary::PreviewMesh(USkeletalMesh* Mesh)
{
    if (!IsInGameThread() || !IsValid(Mesh)) return nullptr;
    if (Mesh->IsCompiling())
    {
        USkinnedAsset* Pending[] = {Mesh};
        FSkinnedAssetCompilingManager::Get().FinishCompilation(Pending);
    }
    if (Mesh->IsCompiling() ||
        Mesh->GetRefSkeleton().GetRawBoneNum() < 2) return nullptr;
    auto* Preview = NewObject<UPoseableMeshComponent>(GetTransientPackage(), NAME_None, RF_Transient);
    Preview->SetSkinnedAssetAndUpdate(Mesh);
    if (!Preview->AllocateTransformData()) return nullptr;
    return Preview;
}

TArray<FVector> UCTSkinLibrary::SampleSkin(UPoseableMeshComponent* Preview, int32 Stride)
{
    if (!IsInGameThread() || !IsValid(Preview) || !Preview->HasAnyFlags(RF_Transient) ||
        (!IsPreview(Preview) && (Preview->GetOuter() != GetTransientPackage() || Preview->IsRegistered())) ||
        Preview->LeaderPoseComponent.IsValid() || Stride < 1 || Stride > 4096) return {};
    USkeletalMesh* Mesh = Cast<USkeletalMesh>(Preview->GetSkinnedAsset());
    if (!IsValid(Mesh) || Mesh->IsCompiling() || !Preview->RequiredBones.IsValid() ||
        Mesh->GetRefSkeleton().GetNum() != Preview->GetNumComponentSpaceTransforms()) return {};
    auto* Render = Mesh->GetResourceForRendering();
    if (!Render || Render->LODRenderData.IsEmpty() || Render->CurrentFirstLODIdx != 0) return {};
    const auto& Lod = Render->LODRenderData[0];
    FSkinWeightVertexBuffer* Weights = Preview->GetSkinWeightBuffer(0);
    const uint32 Count = Lod.GetNumVertices();
    if (Count == 0 || Count > 1000000 || !Weights || Weights->GetNumVertices() != Count ||
        !Weights->GetDataVertexBuffer()->GetWeightData() ||
        !Lod.StaticVertexBuffers.PositionVertexBuffer.GetVertexData()) return {};
    Preview->RefreshBoneTransforms();
    TArray<FMatrix44f> Matrices;
    Preview->GetCurrentRefToLocalMatrices(Matrices, 0);
    if (Matrices.Num() < Mesh->GetRefSkeleton().GetRawBoneNum()) return {};
    TArray<FVector> Result;
    for (uint32 i = 0; i < Count; i += Stride)
    {
        const FVector V(USkinnedMeshComponent::GetSkinnedVertexPosition(Preview, i, Lod, *Weights, Matrices));
        if (V.ContainsNaN()) return {};
        Result.Add(V);
    }
    return Result;
}

static UPoseableMeshComponent* BeginPreview(UWorld* World, USkeletalMesh* Mesh, bool Color)
{
    if (!IsInGameThread() || !IsValid(World) || (World->WorldType != EWorldType::Editor &&
        !(Color && World->WorldType == EWorldType::PIE)) ||
        !World->Scene || !FApp::CanEverRender() || Owner.IsValid() || !IsValid(Mesh)) return nullptr;
    if (Mesh->IsCompiling())
    {
        USkinnedAsset* Pending[] = {Mesh};
        FSkinnedAssetCompilingManager::Get().FinishCompilation(Pending);
    }
    if (Mesh->IsCompiling() || Mesh->GetRefSkeleton().GetRawBoneNum()<2) return nullptr;
    FActorSpawnParameters Params;
    Params.ObjectFlags = RF_Transient;
    Params.bHideFromSceneOutliner = true;
    Params.bTemporaryEditorActor = true;
    auto* Actor = World->SpawnActor<AActor>(Params);
    if (!Actor) return nullptr;
    auto* P = NewObject<UPoseableMeshComponent>(Actor, NAME_None, RF_Transient);
    Actor->SetRootComponent(P);
    P->SetSkinnedAssetAndUpdate(Mesh);
    P->SetForcedLOD(1);
    P->SetCastShadow(false);
    P->RegisterComponent();
    if (!P->IsRegistered() || !P->RequiredBones.IsValid())
    {
        World->DestroyActor(Actor);
        return nullptr;
    }
    auto* C = NewObject<USceneCaptureComponent2D>(Actor, NAME_None, RF_Transient);
    C->bCaptureEveryFrame = false;
    C->bCaptureOnMovement = false;
    C->bAlwaysPersistRenderingState = true;
    C->CaptureSource = Color ? SCS_FinalColorLDR : SCS_SceneDepth;
    if (Color)
    {
        C->ShowFlags.SetTemporalAA(false);
        C->ShowFlags.SetMotionBlur(false);
        C->PostProcessSettings.bOverride_AutoExposureMinBrightness = true;
        C->PostProcessSettings.bOverride_AutoExposureMaxBrightness = true;
        C->PostProcessSettings.AutoExposureMinBrightness = 1;
        C->PostProcessSettings.AutoExposureMaxBrightness = 1;
        auto* Light = NewObject<UPointLightComponent>(Actor, NAME_None, RF_Transient);
        Light->SetMobility(EComponentMobility::Movable);
        Light->SetCastShadows(false);
        Light->SetWorldLocation(FVector(80,220,220));
        Light->SetIntensity(4500);
        Light->RegisterComponent();
    }
    C->PrimitiveRenderMode = ESceneCapturePrimitiveRenderMode::PRM_UseShowOnlyList;
    C->ShowOnlyComponent(P);
    C->FOVAngle = 40.0f;
    C->SetWorldLocationAndRotation(FVector(0,300,90), FRotator(0,-90,0));
    auto* Target = NewObject<UTextureRenderTarget2D>(C, NAME_None, RF_Transient);
    Target->InitCustomFormat(192,192,Color ? PF_B8G8R8A8 : PF_R32_FLOAT,!Color);
    Target->UpdateResourceImmediate(true);
    C->TextureTarget = Target;
    C->RegisterComponent();
    Active = P;
    Camera = C;
    Owner = Actor;
    return P;
}

UPoseableMeshComponent* UCTSkinLibrary::BeginLevelPreview(UWorld* World, USkeletalMesh* Mesh)
{
    return BeginPreview(World, Mesh, false);
}

UPoseableMeshComponent* UCTSkinLibrary::BeginColorPreview(UWorld* World, USkeletalMesh* Mesh)
{
    if (!IsInGameThread() || !IsValid(Mesh) || !IsValid(World) || Owner.IsValid() ||
        (World->WorldType!=EWorldType::Editor && World->WorldType!=EWorldType::PIE) ||
        !World->Scene || !FApp::CanEverRender()) return nullptr;
    if (Mesh->IsCompiling())
    {
        USkinnedAsset* Pending[] = {Mesh};
        FSkinnedAssetCompilingManager::Get().FinishCompilation(Pending);
    }
    if (Mesh->IsCompiling()) return nullptr;
    for (const auto& Slot : Mesh->GetMaterials())
    {
        UMaterialInterface* Mat = Slot.MaterialInterface;
        if (!IsValid(Mat)) return nullptr;
        Mat->EnsureIsComplete();
    }
    return BeginPreview(World, Mesh, true);
}

TArray<int32> UCTSkinLibrary::RenderColorPreview(UPoseableMeshComponent* P)
{
    if (!IsInGameThread() || !IsPreview(P) || !Camera->IsRegistered() ||
        !IsValid(Camera->TextureTarget) || Camera->CaptureSource != SCS_FinalColorLDR ||
        !P->GetWorld() || !P->GetWorld()->Scene || P->GetNumMaterials() < 1) return {};
    for (int32 i=0; i<P->GetNumMaterials(); ++i)
    {
        auto* Mat = P->GetMaterial(i);
        if (!IsValid(Mat)) return {};
        auto* Base = Mat->GetMaterial();
        if (!IsValid(Base) || Base == UMaterial::GetDefaultMaterial(MD_Surface) ||
            !Mat->IsComplete()) return {};
    }
    P->MarkRenderDynamicDataDirty();
    Camera->CaptureScene();
    auto* Target = Camera->TextureTarget->GameThread_GetRenderTargetResource();
    TArray<FColor> Pixels;
    if (!Target || !Target->ReadPixels(Pixels) || Pixels.Num()!=192*192) return {};
    int32 Lit = 0, Colored = 0;
    for (const auto& Pixel : Pixels)
    {
        const int32 Peak = FMath::Max3(Pixel.R,Pixel.G,Pixel.B);
        Lit += Peak > 12;
        Colored += Peak - FMath::Min3(Pixel.R,Pixel.G,Pixel.B) > 8;
    }
    return {Lit, Colored, P->GetNumMaterials(),
        static_cast<int32>(FCrc::MemCrc32(Pixels.GetData(), Pixels.Num()*sizeof(FColor)))};
}

TArray<int32> UCTSkinLibrary::RenderLevelPreview(UPoseableMeshComponent* P)
{
    if (!IsInGameThread() || !IsPreview(P) || !Camera->IsRegistered() ||
        !IsValid(Camera->TextureTarget) || Camera->CaptureSource != SCS_SceneDepth) return {};
    P->MarkRenderDynamicDataDirty();
    Camera->CaptureScene();
    auto* Target = Camera->TextureTarget->GameThread_GetRenderTargetResource();
    TArray<FLinearColor> Pixels;
    FReadSurfaceDataFlags Flags(RCM_MinMax);
    Flags.SetLinearToGamma(false);
    if (!Target || !Target->ReadLinearColorPixels(Pixels,Flags) || Pixels.Num()!=192*192) return {};
    int32 Count = 0;
    TArray<uint16> Depth;
    Depth.Reserve(Pixels.Num());
    for (const auto& Pixel : Pixels)
    {
        const bool Hit = Pixel.R > 100 && Pixel.R < 500;
        Count += Hit;
        Depth.Add(Hit ? FMath::RoundToInt(Pixel.R*100) : 0);
    }
    return {Count, static_cast<int32>(FCrc::MemCrc32(Depth.GetData(), Depth.Num()*sizeof(uint16)))};
}

bool UCTSkinLibrary::EndLevelPreview(UPoseableMeshComponent* P)
{
    if (!IsInGameThread() || !IsPreview(P)) return false;
    auto* World = P->GetWorld();
    if (!World || !World->DestroyActor(Owner.Get())) return false;
    Owner.Reset();
    Active.Reset();
    Camera.Reset();
    return true;
}
