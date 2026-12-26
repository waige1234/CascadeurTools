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

UPoseableMeshComponent* UCTSkinLibrary::BeginLevelPreview(UWorld* World, USkeletalMesh* Mesh)
{
    if (!IsInGameThread() || !IsValid(World) || World->WorldType != EWorldType::Editor ||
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
    C->CaptureSource = SCS_SceneDepth;
    C->PrimitiveRenderMode = ESceneCapturePrimitiveRenderMode::PRM_UseShowOnlyList;
    C->ShowOnlyComponent(P);
    C->FOVAngle = 40.0f;
    C->SetWorldLocationAndRotation(FVector(0,300,90), FRotator(0,-90,0));
    auto* Target = NewObject<UTextureRenderTarget2D>(C, NAME_None, RF_Transient);
    Target->InitCustomFormat(192,192,PF_R32_FLOAT,true);
    Target->UpdateResourceImmediate(true);
    C->TextureTarget = Target;
    C->RegisterComponent();
    Active = P;
    Camera = C;
    Owner = Actor;
    return P;
}

TArray<int32> UCTSkinLibrary::RenderLevelPreview(UPoseableMeshComponent* P)
{
    if (!IsInGameThread() || !IsPreview(P) || !Camera->IsRegistered() ||
        !IsValid(Camera->TextureTarget)) return {};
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
