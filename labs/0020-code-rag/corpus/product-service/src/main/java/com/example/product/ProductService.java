package com.example.product;

import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.List;

@Service
public class ProductService {

    private final ProductRepository repository;
    private final SkuRepository skuRepository;

    public ProductService(ProductRepository repository, SkuRepository skuRepository) {
        this.repository = repository;
        this.skuRepository = skuRepository;
    }

    public List<ProductView> listProducts(int page) {
        List<Product> products = repository.findPage(page);
        return enrich(products);
    }

    private List<ProductView> enrich(List<Product> products) {
        List<ProductView> views = new ArrayList<>();
        for (Product product : products) {
            // BUG: one SELECT per product; 500 products means 500 queries.
            List<Sku> skus = skuRepository.findById(product.getId());
            views.add(ProductView.from(product, skus));
        }
        return views;
    }
}
