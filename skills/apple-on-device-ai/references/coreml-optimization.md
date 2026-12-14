# Core ML Optimization Reference

Complete reference for optimizing Core ML models: quantization, palettization,
pruning, performance tuning, and profiling.
Keep conversion/optimization handoffs focused on Python-side tooling and
profiling decisions. Defer Swift prediction/runtime wiring to the sibling
`coreml` skill unless the user explicitly asks for app integration code.

## Contents

- [Optimization Technique Selection](#optimization-technique-selection)
- [Post-Training Weight Quantization (Data-Free)](#post-training-weight-quantization-data-free)
- [Palettization (Weight Clustering)](#palettization-weight-clustering)
- [Pruning (Weight Sparsification)](#pruning-weight-sparsification)
- [Joint Compression (Stacking Techniques)](#joint-compression-stacking-techniques)
- [Per-Op Configuration](#per-op-configuration)
- [Quantization-Aware Training (QAT)](#quantization-aware-training-qat)
- [Swift Integration Handoff](#swift-integration-handoff)
- [Neural Engine Best Practices](#neural-engine-best-practices)
- [Model Loading Optimization](#model-loading-optimization)
- [Profiling](#profiling)
- [Common Optimization Mistakes](#common-optimization-mistakes)

## Optimization Technique Selection

| Technique | Size Reduction | Accuracy Impact | Best Compute Unit | Min OS |
|---|---|---|---|---|
| INT8 per-channel | ~4x | Low | CPU/GPU | iOS 16 |
| INT4 per-block | ~8x | Medium | GPU | iOS 18 |
| Palettization 4-bit | ~8x | Low-Medium | Neural Engine | iOS 16 |
| Palettization 2-bit | ~16x | Medium-High | Neural Engine | iOS 16 |
| W8A8 (weights+activations) | ~4x | Low | ANE (A17 Pro/M4+) | iOS 17 |
| Pruning 50% | ~2x | Low | CPU/ANE | iOS 16 |
| Pruning 75% | ~4x | Medium | CPU/ANE | iOS 16 |

## Post-Training Weight Quantization (Data-Free)

### INT8 Per-Channel Symmetric

```python
import coremltools as ct
import coremltools.optimize as cto

model = ct.models.MLModel("model.mlpackage")

op_config = cto.coreml.OpLinearQuantizerConfig(
    mode="linear_symmetric",  # or "linear" (asymmetric with zero-point)
    weight_threshold=512,     # only quantize tensors with > N elements
)
config = cto.coreml.OptimizationConfig(global_config=op_config)
compressed = cto.coreml.linear_quantize_weights(model, config=config)
compressed.save("model_int8.mlpackage")
```

### INT4 Per-Block (PyTorch, Data-Free)

```python
import coremltools.optimize as cto

config = cto.torch.quantization.PostTrainingQuantizerConfig.from_dict({
    "global_config": {
        "weight_dtype": "int4",
        "granularity": "per_block",
        "block_size": 128,
    }
})
quantizer = cto.torch.quantization.PostTrainingQuantizer(model, config)
quantized_model = quantizer.compress()
```

### GPTQ Calibration-Based Quantization

```python
config = cto.torch.layerwise_compression.LayerwiseCompressorConfig.from_dict({
    "global_config": {
        "algorithm": "gptq",
        "weight_dtype": 4,
        "granularity": "per_block",
        "block_size": 128,
    },
    "calibration_nsamples": 16,
})
compressor = cto.torch.layerwise_compression.LayerwiseCompressor(model, config)
compressed_model = compressor.compress(calibration_dataloader)
```

## Palettization (Weight Clustering)

Especially effective on the Neural Engine. 4-bit palettization typically
preserves accuracy better than 4-bit linear quantization.

### Post-Conversion Palettization

```python
op_config = cto.coreml.OpPalettizerConfig(
    mode="kmeans",                     # "kmeans" or "uniform"
    nbits=4,                           # {1, 2, 3, 4, 6, 8}
    granularity="per_grouped_channel", # iOS 18+ for grouped
    group_size=16,
)
config = cto.coreml.OptimizationConfig(global_config=op_config)
palettized = cto.coreml.palettize_weights(model, config=config)
```

### Available Bit Widths

| Bits | Unique Values | Size Reduction | Typical Quality |
|---|---|---|---|
| 8 | 256 | ~2x | Excellent |
| 6 | 64 | ~2.7x | Very good |
| 4 | 16 | ~8x | Good |
| 3 | 8 | ~10.7x | Moderate |
| 2 | 4 | ~16x | Fair |
| 1 | 2 | ~32x | Poor (binary) |

## Pruning (Weight Sparsification)

### Magnitude Pruning

```python
config = cto.coreml.OptimizationConfig(
    global_config=cto.coreml.OpMagnitudePrunerConfig(
        target_sparsity=0.75,
        weight_threshold=2048,
    )
)
pruned = cto.coreml.prune_weights(model, config=config)
```

### Threshold Pruning

```python
config = cto.coreml.OptimizationConfig(
    global_config=cto.coreml.OpThresholdPrunerConfig(
        threshold=1e-12,
        minimum_sparsity_percentile=0.5,
    )
)
pruned = cto.coreml.prune_weights(model, config=config)
```

## Joint Compression (Stacking Techniques)

Apply multiple compression techniques in sequence:

```python
# Palettize first, then prune on top
palettized = cto.coreml.palettize_weights(model, pal_config)
final = cto.coreml.prune_weights(
    palettized, prune_config, joint_compression=True
)
```

## Per-Op Configuration

Fine-grained control over which operations get compressed:

```python
config = cto.coreml.OptimizationConfig(
    global_config=global_op_config,
    op_type_configs={
        "linear": linear_config,
        "conv": conv_config,
    },
    op_name_configs={
        "embedding_layer": None,  # None = skip compression
    },
)
```

## Quantization-Aware Training (QAT)

Train with quantization in the loop for best accuracy:

```python
from coremltools.optimize.torch.quantization import (
    LinearQuantizer, LinearQuantizerConfig, ModuleLinearQuantizerConfig
)

config = LinearQuantizerConfig(
    global_config=ModuleLinearQuantizerConfig(
        quantization_scheme="symmetric",
        milestones=[0, 1000, 1000, 0],
    )
)
quantizer = LinearQuantizer(model, config)
quantizer.prepare(example_inputs=[1, 3, 224, 224], inplace=True)

# Training loop
for inputs, labels in data:
    output = model(inputs)
    loss = loss_fn(output, labels)
    loss.backward()
    optimizer.step()
    quantizer.step()

model = quantizer.finalize(inplace=True)
```

## Swift Integration Handoff

Give the app team the final model version, feature names, shapes, input preprocessing, output tolerances and validated fixtures. Use the `coreml` skill for Swift loading, prediction, `MLTensor`, `NLModel` and Vision integration. Compare single inputs, streams and known batches with the app’s actual workload. [WWDC23 session 10049](https://sosumi.ai/videos/play/wwdc2023/10049) shows how hardware, model operations and competing load affect throughput.

## Neural Engine Best Practices

1. Use EnumeratedShapes instead of RangeDim for ANE optimization
2. Avoid unsupported ANE ops -- they cause fallback to CPU/GPU with transfer
   overhead
3. Use palettization (4-bit or 6-bit) for best ANE memory/latency gains
4. W8A8 quantization on A17 Pro / M4+ enables optimized INT8 compute on ANE

## Model Loading Optimization

1. Bundle a compiled `.mlmodelc` or persist a downloaded model’s compiled output at a stable, versioned location.
2. Measure uncached and cached loads separately. First use may still specialize the model for a device. Expect Core ML to rebuild the cache after model or system changes.
3. Use `MLComputePlan` (iOS 17.4+) for estimated cost and preferred device placement. Use Instruments for actual load and prediction times.

## Profiling

1. **Xcode Performance tab** -- open .mlpackage in Xcode to see load time,
   prediction time, per-op compute unit assignment
2. **Core ML Instrument** in Instruments app -- runtime profiling
3. **MLComputePlan API** -- programmatic access to profiling data
4. **coremltools debugging** -- MLModelValidator, MLModelComparator,
   MLModelInspector, MLModelBenchmarker

### Reshape Frequency Hint

```python
model = ct.models.MLModel("model.mlpackage",
    optimization_hints={
        "reshapeFrequency": ct.ReshapeFrequency.Infrequent
    })
```

## Common Optimization Mistakes

1. **Skipping validation after compression.** Compare outputs with the original model using fixed fixtures and task-specific tolerances.
2. **Compressing small tensors indiscriminately.** Test `weight_threshold` against model size and dequantization cost.
3. **Assuming a compute configuration wins everywhere.** Start with `.all`. Measure alternatives such as `.cpuOnly` when background constraints or competing GPU work affect execution.
4. **Profiling only in Simulator.** [Simulator translates Metal calls to the host Mac GPU](https://sosumi.ai/documentation/metal/developing-metal-apps-that-run-in-simulator). Measure latency, memory and Neural Engine placement on physical target devices.
