<?php

return new class extends \Illuminate\Database\Migrations\Migration
{
    public function up(): void
    {
        \Illuminate\Support\Facades\Schema::create('bench_items', function ($table) {
            $table->id();
            $table->string('marker', 32)->index();
            $table->string('value', 32);
            $table->timestamps();
        });
    }

    public function down(): void
    {
        \Illuminate\Support\Facades\Schema::dropIfExists('bench_items');
    }
};
