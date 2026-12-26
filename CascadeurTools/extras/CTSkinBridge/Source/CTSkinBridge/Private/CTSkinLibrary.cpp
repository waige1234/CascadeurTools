#include "CTSkinLibrary.h"

#include "Components/PoseableMeshComponent.h"
#include "Engine/SkeletalMesh.h"
#include "SkinnedAssetCompiler.h"
#include "Modules/ModuleManager.h"
#include "Rendering/SkeletalMeshRenderData.h"
#include "Rendering/SkinWeightVertexBuffer.h"

IMPLEMENT_MODULE(FDefaultModuleImpl, CTSkinBridge)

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
        Preview->GetOuter() != GetTransientPackage() || Preview->IsRegistered() ||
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
