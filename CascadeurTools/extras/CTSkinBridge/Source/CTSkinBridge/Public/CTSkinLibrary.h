#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "CTSkinLibrary.generated.h"

class UPoseableMeshComponent;
class USkeletalMesh;

UCLASS()
class CTSKINBRIDGE_API UCTSkinLibrary : public UBlueprintFunctionLibrary
{
    GENERATED_BODY()
public:
    UFUNCTION(BlueprintCallable, Category="CTSkin")
    static UPoseableMeshComponent* PreviewMesh(USkeletalMesh* Mesh);

    UFUNCTION(BlueprintCallable, Category="CTSkin")
    static TArray<FVector> SampleSkin(UPoseableMeshComponent* Preview, int32 Stride);
};
