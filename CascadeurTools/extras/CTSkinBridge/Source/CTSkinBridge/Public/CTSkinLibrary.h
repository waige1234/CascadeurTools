#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "CTSkinLibrary.generated.h"

class UPoseableMeshComponent;
class USkeletalMesh;
class UWorld;

UCLASS()
class CTSKINBRIDGE_API UCTSkinLibrary : public UBlueprintFunctionLibrary
{
    GENERATED_BODY()
public:
    UFUNCTION(BlueprintCallable, Category="CTSkin")
    static UPoseableMeshComponent* PreviewMesh(USkeletalMesh* Mesh);

    UFUNCTION(BlueprintCallable, Category="CTSkin")
    static TArray<FVector> SampleSkin(UPoseableMeshComponent* Preview, int32 Stride);

    UFUNCTION(BlueprintCallable, Category="CTSkin")
    static UPoseableMeshComponent* BeginLevelPreview(UWorld* LevelWorld, USkeletalMesh* Mesh);

    UFUNCTION(BlueprintCallable, Category="CTSkin")
    static TArray<int32> RenderLevelPreview(UPoseableMeshComponent* Preview);

    UFUNCTION(BlueprintCallable, Category="CTSkin")
    static UPoseableMeshComponent* BeginColorPreview(UWorld* LevelWorld, USkeletalMesh* Mesh);

    UFUNCTION(BlueprintCallable, Category="CTSkin")
    static TArray<int32> RenderColorPreview(UPoseableMeshComponent* Preview);

    UFUNCTION(BlueprintCallable, Category="CTSkin")
    static bool EndLevelPreview(UPoseableMeshComponent* Preview);
};
